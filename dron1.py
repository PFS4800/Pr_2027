import time
import serial
from datetime import datetime
import RPi.GPIO as GPIO
import ms5837
from ina219 import INA219
from w1thermsensor import W1ThermSensor

# --- НАСТРОЙКИ ПИНОВ И ПОРОГОВ ---
WATER_SENSOR_PIN = 17
CHARGED_SIGNAL_PIN = 27         # Пин постоянного сигнала о полной зарядке

LOW_BATTERY_V = 10.8            # Порог разряда с запасом (Вольт)
LOW_BATTERY_CONFIRM_SEC = 3.0   # Сколько секунд должен держаться низкий заряд (защита от просадок)

FULL_BATTERY_V = 12.6           # Напряжение полного заряда (Вольт)
CHARGE_END_CURRENT_MA = 150.0   # Ток в мА, ниже которого зарядка считается завершенной

REVERSE_TIME_MULT = 1.25        # Коэффициент времени на реверс (+25% к времени возврата)

DAY_START_HOUR = 8              # Начало дня (08:00)
DAY_END_HOUR = 20               # Конец дня (20:00)

MISSION_FILE = "mission.txt"
LOG_FILE = "status_log.txt"

# Пины реверсивных моторов
MOTOR_PINS = {
    1: {"pwm": 12, "in1": 5,  "in2": 6},
    2: {"pwm": 13, "in1": 16, "in2": 20},
    3: {"pwm": 18, "in1": 23, "in2": 24},
    4: {"pwm": 19, "in1": 25, "in2": 8},
}

# --- ИНИЦИАЛИЗАЦИЯ GPIO И МОТОРОВ ---
GPIO.setmode(GPIO.BCM)
GPIO.setup(WATER_SENSOR_PIN, GPIO.IN)
GPIO.setup(CHARGED_SIGNAL_PIN, GPIO.OUT, initial=GPIO.LOW)

motor_pwms = {}
for m_id, pins in MOTOR_PINS.items():
    GPIO.setup(pins["pwm"], GPIO.OUT)
    GPIO.setup(pins["in1"], GPIO.OUT, initial=GPIO.LOW)
    GPIO.setup(pins["in2"], GPIO.OUT, initial=GPIO.LOW)
    pwm = GPIO.PWM(pins["pwm"], 1000)
    pwm.start(0)
    motor_pwms[m_id] = pwm

# --- БЕЗОПАСНАЯ ИНИЦИАЛИЗАЦИЯ ДАТЧИКОВ ---
try:
    pressure_sensor = ms5837.MS5837_30BA()
    if not pressure_sensor.init():
        print("Предупреждение: MS5837-30BA не инициализирован!")
        pressure_sensor = None
    else:
        pressure_sensor.setFluidDensity(ms5837.DENSITY_SALTWATER)
except Exception as e:
    print(f"Ошибка старта датчика давления: {e}")
    pressure_sensor = None

try:
    ina = INA219(shunt_ohms=0.1)
    ina.configure()
except Exception as e:
    print(f"Ошибка старта INA219: {e}")
    ina = None

try:
    temp_sensor = W1ThermSensor()
except Exception as e:
    print(f"Ошибка старта термометра DS18B20: {e}")
    temp_sensor = None

try:
    sonar_uart = serial.Serial('/dev/ttyUSB0', baudrate=9600, timeout=0.2)
except Exception as e:
    print(f"Ошибка открытия порта эхолота: {e}")
    sonar_uart = None


# --- УПРАВЛЕНИЕ РЕВЕРСИВНЫМИ МОТОРАМИ ---
def set_motor(motor_id, speed):
    if motor_id not in MOTOR_PINS:
        return
    pins = MOTOR_PINS[motor_id]
    pwm = motor_pwms[motor_id]
    speed = max(-100, min(100, speed))

    if speed > 0:
        GPIO.output(pins["in1"], GPIO.HIGH)
        GPIO.output(pins["in2"], GPIO.LOW)
        pwm.ChangeDutyCycle(speed)
    elif speed < 0:
        GPIO.output(pins["in1"], GPIO.LOW)
        GPIO.output(pins["in2"], GPIO.HIGH)
        pwm.ChangeDutyCycle(abs(speed))
    else:
        GPIO.output(pins["in1"], GPIO.LOW)
        GPIO.output(pins["in2"], GPIO.LOW)
        pwm.ChangeDutyCycle(0)


def stop_all_motors():
    for m_id in MOTOR_PINS:
        set_motor(m_id, 0)


# --- ЗАЩИЩЕННЫЙ ОПРОС ДАТЧИКОВ ---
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
    # 1. Протечка
    try:
        leak = (GPIO.input(WATER_SENSOR_PIN) == GPIO.HIGH)
    except Exception:
        leak = False

    # 2. Давление и глубина
    depth_m, pressure_mbar = None, None
    if pressure_sensor:
        try:
            if pressure_sensor.read():
                depth_m = round(pressure_sensor.depth(), 2)
                pressure_mbar = round(pressure_sensor.pressure(), 1)
        except Exception:
            pass

    # 3. Температура
    temp_c = None
    if temp_sensor:
        try:
            temp_c = round(temp_sensor.get_temperature(), 1)
        except Exception:
            pass

    # 4. Ток и напряжение
    voltage_v, current_ma = None, None
    if ina:
        try:
            voltage_v = round(ina.voltage(), 2)
            current_ma = round(ina.current(), 1)
        except Exception:
            pass

    # 5. Эхолот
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
    try:
        with open(filename, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                try:
                    parts = line.replace("|", " ").split()
                    start_time_str = parts[0]
                    h, m = map(int, start_time_str.split(":"))
                    start_minutes = h * 60 + m

                    commands = []
                    nums = parts[1:]
                    for i in range(0, len(nums), 3):
                        if i + 2 < len(nums):
                            commands.append({
                                "motor": int(nums[i]),
                                "speed": float(nums[i + 1]),
                                "duration": float(nums[i + 2])
                            })

                    tasks.append({
                        "time_str": start_time_str,
                        "start_minutes": start_minutes,
                        "commands": commands,
                        "done": False
                    })
                except Exception as e:
                    print(f"Ошибка в файле {filename} на строке {line_num} ('{line}'): {e}. Строка пропущена.")
    except FileNotFoundError:
        print(f"Внимание: файл {filename} не найден!")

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


# --- ВСПОМОГАТЕЛЬНАЯ ФУНКЦИЯ ЗАПУСКА ВОЗВРАТА ДОМОЙ ---
def trigger_return_home(reason, active_task, task_start_time, now_ts, history_log):
    print(f"АВАРИЙНЫЙ ВОЗВРАТ НА БАЗУ! Причина: {reason}")
    
    # Если дрон был в середине шага — дописываем фактически пройденное время
    if active_task is not None:
        elapsed = now_ts - task_start_time
        for cmd in active_task["commands"]:
            actual_dur = min(elapsed, cmd["duration"])
            if actual_dur > 0:
                history_log.append((cmd["motor"], cmd["speed"], actual_dur))

    stop_all_motors()
    GPIO.output(CHARGED_SIGNAL_PIN, GPIO.LOW)

    # Строим обратный маршрут с коэффициентом компенсации реверса
    rth_queue = []
    for m_id, spd, dur in reversed(history_log):
        rth_queue.append({
            "motor": m_id,
            "speed": -spd,
            "duration": dur * REVERSE_TIME_MULT
        })
    history_log.clear()
    return rth_queue


# --- ГЛАВНЫЙ ЦИКЛ ---
if __name__ == "__main__":
    tasks = load_mission(MISSION_FILE)
    
    # Пропускаем задачи, время которых уже прошло до момента включения
    now = datetime.now()
    current_minutes = now.hour * 60 + now.minute
    for t in tasks:
        if t["start_minutes"] < current_minutes:
            t["done"] = True

    state = "IDLE"              # IDLE, EXECUTING, RETURN_HOME, CHARGING, NIGHT_WAIT
    active_task = None
    task_start_time = 0.0
    
    history_log = []
    rth_queue = []
    rth_current_cmd = None
    rth_cmd_start = 0.0

    low_batt_timer = None       # Таймер подтверждения просадки напряжения
    last_log_hour = -1

    try:
        while True:
            now = datetime.now()
            now_ts = time.time()
            current_minutes = now.hour * 60 + now.minute

            sensors = read_all_sensors()
            voltage = sensors["voltage_v"]
            current = sensors["current_ma"]
            leak = sensors["leak"]

            # 1. Ежечасное логирование
            if now.hour != last_log_hour:
                log_hourly_status(state, sensors)
                last_log_hour = now.hour

            # 2. ПРОВЕРКА АВАРИЙНЫХ СИТУАЦИЙ (если еще не возвращаемся и не на базе)
            if state not in ["RETURN_HOME", "CHARGING"]:
                
                # Авария 1: Протечка воды внутрь корпуса (срабатывает мгновенно!)
                if leak:
                    rth_queue = trigger_return_home("ПРОТЕЧКА КОРПУСА!", active_task, task_start_time, now_ts, history_log)
                    active_task = None
                    rth_current_cmd = None
                    state = "RETURN_HOME"

                # Авария 2: Низкий заряд батареи (с фильтром от кратковременной просадки в 3 сек)
                elif voltage is not None and voltage <= LOW_BATTERY_V:
                    if low_batt_timer is None:
                        low_batt_timer = now_ts
                    elif now_ts - low_batt_timer >= LOW_BATTERY_CONFIRM_SEC:
                        rth_queue = trigger_return_home(f"Низкий заряд ({voltage}V)", active_task, task_start_time, now_ts, history_log)
                        active_task = None
Используйте код с осторожностью.
rth_current_cmd = None
low_batt_timer = None
state = "RETURN_HOME"
else:
# Если напряжение восстановилось — сбрасываем таймер просадки
low_batt_timer = None
# 3. ОБРАБОТКА СОСТОЯНИЙ
if state == "RETURN_HOME":
if rth_current_cmd is None:
if rth_queue:
rth_current_cmd = rth_queue.pop(0)
rth_cmd_start = now_ts
set_motor(rth_current_cmd["motor"], rth_current_cmd["speed"])
print(f"Возврат: мотор {rth_current_cmd['motor']}, реверс {rth_current_cmd['speed']}%, {rth_current_cmd['duration']:.1f}с")
else:
print("Возврат завершен. На базе, ожидаю зарядки.")
stop_all_motors()
state = "CHARGING"
else:
if now_ts - rth_cmd_start >= rth_current_cmd["duration"]:
set_motor(rth_current_cmd["motor"], 0)
rth_current_cmd = None
elif state == "CHARGING":
stop_all_motors()
# Проверяем оба условия: напряжение достигло максимума И ток заряда упал до минимума
if voltage is not None and current is not None:
if voltage >= FULL_BATTERY_V and abs(current) <= CHARGE_END_CURRENT_MA:
print(f"Аккумулятор полностью заряжен ({voltage}V, ток {current}mA)! Подаю постоянный сигнал на GPIO {CHARGED_SIGNAL_PIN}.")
GPIO.output(CHARGED_SIGNAL_PIN, GPIO.HIGH)
state = "IDLE"
else:
# Проверка дневного окна
is_daytime = (DAY_START_HOUR <= now.hour < DAY_END_HOUR)
if not is_daytime:
if state != "NIGHT_WAIT":
print("Наступила ночь. Приостанавливаю работу до утра.")
stop_all_motors()
active_task = None
state = "NIGHT_WAIT"
else:
if state == "NIGHT_WAIT":
state = "IDLE"
if state == "EXECUTING" and active_task:
elapsed = now_ts - task_start_time
all_finished = True
for cmd in active_task["commands"]:
if elapsed < cmd["duration"]:
set_motor(cmd["motor"], cmd["speed"])
all_finished = False
else:
set_motor(cmd["motor"], 0)
if all_finished:
print(f"Задача на {active_task['time_str']} выполнена.")
for cmd in active_task["commands"]:
history_log.append((cmd["motor"], cmd["speed"], cmd["duration"]))
active_task["done"] = True
active_task = None
state = "IDLE"
elif state == "IDLE":
for t in tasks:
if not t["done"] and current_minutes >= t["start_minutes"]:
print(f"Время {t['time_str']}! Запускаю алгоритм.")
GPIO.output(CHARGED_SIGNAL_PIN, GPIO.LOW)
active_task = t
task_start_time = now_ts
state = "EXECUTING"
break
time.sleep(0.1)
except KeyboardInterrupt:
print("Остановка программы пользователем.")
finally:
stop_all_motors()
for pwm in motor_pwms.values():
pwm.stop()
GPIO.cleanup()
if sonar_uart:
sonar_uart.close()
