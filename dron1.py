import time
import serial
import RPi.GPIO as GPIO
import ms5837
from ina219 import INA219
from w1thermsensor import W1ThermSensor

# Настройка пина датчика протечки 
WATER_SENSOR_PIN = 17
GPIO.setmode(GPIO.BCM)
GPIO.setup(WATER_SENSOR_PIN, GPIO.IN)

with open("data.txt", "r", encoding="utf-8") as file:
    text = file.read()


# Инициализация датчика давления и глубины MS5837-30BA 
pressure_sensor = ms5837.MS5837_30BA()
if not pressure_sensor.init():
    raise RuntimeError("MS5837-30BA init failed")
pressure_sensor.setFluidDensity(ms5837.DENSITY_SALTWATER)

# Инициализация датчика тока и напряжения INA219 
ina = INA219(shunt_ohms=0.1)
ina.configure()

# Инициализация герметичного термометра DS18B20 
temp_sensor = W1ThermSensor()

# Инициализация UART-порта для эхолота DYP-L04 
sonar_uart = serial.Serial('/dev/ttyUSB0', baudrate=9600, timeout=0.5)


# Опрос подводного эхолота DYP-L04 и перевод расстояния в метры
def read_sonar():
    sonar_uart.reset_input_buffer()
    sonar_uart.write(b'\x55')  # Команда запроса измерения
    time.sleep(0.05)

    if sonar_uart.in_waiting >= 4:
        data = sonar_uart.read(4)
        if data[0] == 0xFF:
            checksum = (data[0] + data[1] + data[2]) & 0xFF
            if checksum == data[3]:
                distance_mm = (data[1] << 8) + data[2]
                return round(distance_mm / 1000.0, 3)
    return None


# Сбор актуальных показаний со всех 5 датчиков в единый словарь
def read_all_sensors():
    leak = (GPIO.input(WATER_SENSOR_PIN) == GPIO.HIGH)

    if pressure_sensor.read():
        depth_m = round(pressure_sensor.depth(), 2)
        pressure_mbar = round(pressure_sensor.pressure(), 1)
    else:
        depth_m = None
        pressure_mbar = None

    temp_c = round(temp_sensor.get_temperature(), 1)
    voltage_v = round(ina.voltage(), 2)
    current_ma = round(ina.current(), 1)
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


# Главный цикл опроса датчиков с интервалом 0.5 секунды и безопасным завершением
if __name__ == "__main__":
    try:
        while True:
            if 
            
            
            sensors = read_all_sensors()
            print(sensors)
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        GPIO.cleanup()
        sonar_uart.close()

