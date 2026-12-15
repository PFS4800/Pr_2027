import time
import serial
from datetime import datetime
import RPi.GPIO as GPIO
import ms5837
from ina226 import INA226
from w1thermsensor import W1ThermSensor

# --- ТОЧНЫЕ ПИНЫ И ПОРТЫ ПО ЭЛЕКТРИЧЕСКОЙ СХЕМЕ ---
WATER_SENSOR_PIN = 17           # Физический пин 11 (GPIO 17) -> Датчик протечки U4
CHARGED_SIGNAL_PIN = 16         # Физический пин 36 (GPIO 16) -> Реле U9 (IN)

FC_UART_PORT = '/dev/serial0'   # Физические пины 8, 10 (GPIO 14/15) -> Пионер U9 (115200 бод)
SONAR_PORT = '/dev/ttyAMA1'     # Физические пины 27, 28 (GPIO 0/1, UART2) -> Эхолот U2 (9600 бод)

# --- ПОРОГИ АККУМУЛЯТОРА И РАСПИСАНИЕ ---
LOW_BATTERY_V = 10.8            # Порог разряда (Вольт)
LOW_BATTERY_CONFIRM_SEC = 3.0   # Защита от ложной просадки при старте винтов (сек)
FULL_BATTERY_V = 12.6           # Напряжение полного заряда (Вольт)
CHARGE_END_CURRENT_MA = 150.0   # Ток окончания зарядки (мА)

DAY_START_HOUR = 8              # Начало дневной работы (08:00)
DAY_END_HOUR = 20               # Конец дневной работы (20:00)

MISSION_FILE = "mission.txt"
LOG_FILE = "status_log.txt"

# --- ИНИЦИАЛИЗАЦИЯ GPIO ---
GPIO.setmode(GPIO.BCM)
GPIO.setup(WATER_SENSOR_PIN, GPIO.IN)
GPIO.setup(CHARGED_SIGNAL_PIN, GPIO.OUT, initial=GPIO.LOW)

# --- ИНИЦИАЛИЗАЦИЯ UART ---
try:
    fc_uart = serial.Serial(FC_UART_PORT, baudrate=115200, timeout=0.1)
except Exception as e:
    print(f"Ошибка связи с Пионером ({FC_UART_PORT}): {e}")
    fc_uart = None

try:
    sonar_uart = serial.Serial(SONAR_PORT, baudrate=9600, timeout=0.2)
except Exception as e:
    print(f"Ошибка UART эхолота ({SONAR_PORT}): {e}")
    sonar_uart = None

# --- БЕЗОПАСНАЯ ИНИЦИАЛИЗАЦИЯ ДАТЧИКОВ ---
try:
    pressure_sensor = ms5837.MS5837_30BA()
    if not pressure_sensor.init():
        pressure_sensor = None
    else:
        pressure_sensor.setFluidDensity(ms5837.DENSITY_SALTWATER)
except Exception as e:
    print(f"Ошибка MS5837: {e}")
    pressure_sensor = None

try:
    ina = INA226(busnum=1, max_expected_amps=10, shunt_ohms=0.1)
    ina.configure()
except Exception as e:
    print(f"Ошибка INA226: {e}")
    ina = None

try:
    temp_sensor = W1ThermSensor()
except Exception as e:
    print(f"Ошибка DS18B20: {e}")
    temp_sensor = None

# --- ОТПРАВКА КОМАНД В ПИОНЕР ---
last_sent_cmd = None

def send_fc_command(cmd, force=False):
    global last_sent_cmd
    if not fc_uart:
        return
    if cmd != last_sent_cmd or force:
        try:
            fc_uart.write(f"{cmd}\n".encode('utf-8'))
            last_sent_cmd = cmd
            print(f"[UART -> Pioner] Команда: {cmd}")
        except Exception as e:
            print(f"Ошибка отправки UART: {e}")

# --- ОПРОС ДАТЧИКОВ ---
def read_sonar():
    if not sonar_uart:
        return None
    try:
        sonar_uart.reset_input_buffer()
        sonar_uart.write(b'\x55')
        time.sleep(0.05)
        if sonar_uart.in_waiting >= 4:
            data = sonar_uart.read(4)
            if data[0] == 0xFF:
                checksum = (data[0] + data[1] + data[2]) & 0xFF
                if checksum == data[3]:
                    distance_mm = (data[1] << 8) + data[2]
                    return round(distance_mm / 1000.0, 3)
    except Exception:
        pass
    return None

def read_all_sensors():
    try:
        leak = (GPIO.input(WATER_SENSOR_PIN) == GPIO.HIGH)
    except Exception:
        leak = False

    depth_m, pressure_mbar = None, None
    if pressure_sensor:
        try:
            if pressure_sensor.read():
                depth_m = round(pressure_sensor.depth(), 2)
                pressure_mbar = round(pressure_sensor.pressure(), 1)
        except Exception:
            pass

    temp_c = None
    if temp_sensor:
        try:
            temp_c = round(temp_sensor.get_temperature(), 1)
        except Exception:
            pass

    voltage_v, current_ma = None, None
    if ina:
        try:
            voltage_v = round(ina.voltage(), 2)
            current_ma = round(ina.current(), 1)
        except Exception:
            pass

    sonar_m = read_sonar()

    return {
        "leak": leak,
        "depth_m": depth_m,
        "pressure_mbar": pressure_mbar,
        "temp_c": temp_c,
        "voltage_v": voltage_v,
        "current_ma": current_ma,
        "sonar_m": sonar_m
    }

# --- ПАРСИНГ ФАЙЛА АЛГОРИТМА ---
def load_mission(filename):
    tasks = []
    valid_commands = {"FORWARD", "DIVE", "UP", "SURFACE", "RETURN_TO_BASE", "STOP"}
    try:
        with open(filename, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                try:
                    parts = [p.strip() for p in line.split("|")]
                    start_time_str = parts[0]
                    cmd = parts[1].upper()
                    duration = float(parts[2])

                    if cmd not in valid_commands:
                        print(f"Строка {line_num}: неизвестная команда '{cmd}', пропущена.")
                        continue

                    h, m = map(int, start_time_str.split(":"))
                    tasks.append({
                        "time_str": start_time_str,
                        "start_minutes": h * 60 + m,
                        "cmd": cmd,
                        "duration": duration,
                        "done": False
                    })
                except Exception as e:
                    print(f"Ошибка в файле {filename} на строке {line_num}: {e}")
    except FileNotFoundError:
        print(f"Файл {filename} не найден!")

    tasks.sort(key=lambda x: x["start_minutes"])
    return tasks

def log_hourly_status(state, sensors):
    try:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        log_line = f"[{now_str}] Состояние: {state} | Датчики: {sensors}\n"
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(log_line)
        print(f"--> Ежечасный лог записан в {LOG_FILE}")
    except Exception as e:
        print(f"Ошибка записи лога: {e}")

# --- ГЛАВНЫЙ ЦИКЛ ---
if __name__ == "__main__":
    tasks = load_mission(MISSION_FILE)
    
    now = datetime.now()
    current_minutes = now.hour * 60 + now.minute
    for t in tasks:
        if t["start_minutes"] < current_minutes:
            t["done"] = True

    state = "IDLE"              # IDLE, EXECUTING, RETURN_HOME, CHARGING, NIGHT_WAIT
    active_task = None
    task_start_time = 0.0
    low_batt_timer = None
    last_log_hour = -1

    send_fc_command("STOP", force=True)

    try:
        while True:
            now = datetime.now()
            now_ts = time.time()
            current_minutes = now.hour * 60 + now.minute

            sensors = read_all_sensors()
            voltage = sensors["voltage_v"]
            current = sensors["current_ma"]
            leak = sensors["leak"]

            # 1. Ежечасное логирование состояния
            if now.hour != last_log_hour:
                log_hourly_status(state, sensors)
                last_log_hour = now.hour

            # 2. Аварийные проверки (протечка или низкий заряд)
            if state not in ["RETURN_HOME", "CHARGING"]:
                if leak:
                    print("АВАРИЯ: ПРОТЕЧКА! Отправляю команду RETURN_TO_BASE!")
                    GPIO.output(CHARGED_SIGNAL_PIN, GPIO.LOW)
                    send_fc_command("RETURN_TO_BASE", force=True)
                    active_task = None
                    state = "RETURN_HOME"

                elif voltage is not None and voltage <= LOW_BATTERY_V:
                    if low_batt_timer is None:
                        low_batt_timer = now_ts
                    elif now_ts - low_batt_timer >= LOW_BATTERY_CONFIRM_SEC:
                        print(f"АВАРИЯ: Низкий заряд ({voltage}V)! Отправляю RETURN_TO_BASE!")
                        GPIO.output(CHARGED_SIGNAL_PIN, GPIO.LOW)
                        send_fc_command("RETURN_TO_BASE", force=True)
                        active_task = None
                        low_batt_timer = None
                        state = "RETURN_HOME"
                else:
                    low_batt_timer = None

            # 3. Обработка текущего состояния
            if state == "RETURN_HOME":
                send_fc_command("RETURN_TO_BASE")
                if voltage is not None and voltage > LOW_BATTERY_V + 0.5:
                    print("Обнаружено подключение к зарядной станции!")
                    send_fc_command("STOP", force=True)
                    state = "CHARGING"

            elif state == "CHARGING":
                send_fc_command("STOP")
                if voltage is not None and current is not None:
                    if voltage >= FULL_BATTERY_V and abs(current) <= CHARGE_END_CURRENT_MA:
                        print(f"Батарея заряжена ({voltage}V)! Включаю постоянный сигнал на GPIO {CHARGED_SIGNAL_PIN}.")
                        GPIO.output(CHARGED_SIGNAL_PIN, GPIO.HIGH)
                        state = "IDLE"

            else:
                is_daytime = (DAY_START_HOUR <= now.hour < DAY_END_HOUR)

                if not is_daytime:
                    if state != "NIGHT_WAIT":
                        print("Ночное время. Перевожу контроллер в STOP до утра.")
                        send_fc_command("STOP", force=True)
                        active_task = None
                        state = "NIGHT_WAIT"
                else:
                    if state == "NIGHT_WAIT":
                        state = "IDLE"

                    if state == "EXECUTING" and active_task:
                        elapsed = now_ts - task_start_time
                        if elapsed < active_task["duration"]:
                            send_fc_command(active_task["cmd"])
                        else:
                            print(f"Задача {active_task['cmd']} ({active_task['time_str']}) завершена.")
Используйте код с осторожностью.
send_fc_command("STOP", force=True)
active_task["done"] = True
active_task = None
state = "IDLE"
elif state == "IDLE":
for t in tasks:
if not t["done"] and current_minutes >= t["start_minutes"]:
print(f"Время {t['time_str']}! Запускаю команду {t['cmd']} на {t['duration']} сек.")
GPIO.output(CHARGED_SIGNAL_PIN, GPIO.LOW)
active_task = t
task_start_time = now_ts
send_fc_command(t["cmd"], force=True)
state = "EXECUTING"
break
time.sleep(0.1)
except KeyboardInterrupt:
print("Остановка программы.")
finally:
send_fc_command("STOP", force=True)
GPIO.cleanup()
if sonar_uart:
sonar_uart.close()
if fc_uart:
fc_uart.close()
