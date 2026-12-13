-- Инициализация UART для связи с Raspberry Pi (скорость 115200 бод)
local uart = Uart.new(115200)

-- Назначение портов моторов (по схеме M1-M4)
local M_LEFT  = 1 -- Левый маршевый движитель
local M_RIGHT = 2 -- Правый маршевый движитель
local M_VERT1 = 3 -- Передний вертикальный движитель (глубина)
local M_VERT2 = 4 -- Задний вертикальный движитель (глубина)

-- Нейтральный сигнал ШИМ (стоп для реверсивных ESC)
local PWM_STOP = 1500

local function stopMotors()
    ap.setMotor(M_LEFT,  PWM_STOP)
    ap.setMotor(M_RIGHT, PWM_STOP)
    ap.setMotor(M_VERT1, PWM_STOP)
    ap.setMotor(M_VERT2, PWM_STOP)
end

local function executeCommand(cmd)
    if cmd == "FORWARD" then
        -- Плыть вперед с удержанием глубины
        ap.setMotor(M_LEFT,  1700)
        ap.setMotor(M_RIGHT, 1700)
        ap.setMotor(M_VERT1, PWM_STOP)
        ap.setMotor(M_VERT2, PWM_STOP)
    elseif cmd == "DIVE" then
        -- Погружение (вертикальные винты тянут вниз)
        ap.setMotor(M_VERT1, 1300)
        ap.setMotor(M_VERT2, 1300)
    elseif cmd == "UP" or cmd == "SURFACE" then
        -- Подъем / экстренное всплытие
        ap.setMotor(M_LEFT,  PWM_STOP)
        ap.setMotor(M_RIGHT, PWM_STOP)
        ap.setMotor(M_VERT1, 1800)
        ap.setMotor(M_VERT2, 1800)
    elseif cmd == "RETURN_TO_BASE" then
        -- Разворот и ход на зарядную станцию
        ap.setMotor(M_LEFT,  1650)
        ap.setMotor(M_RIGHT, 1350)
    elseif cmd == "STOP" then
        stopMotors()
    end
end

-- Опрос входящих команд от Raspberry Pi каждые 100 мс
local buffer = ""
local function readUartLoop()
    local byte = uart:read()
    while byte ~= nil do
        local char = string.char(byte)
        if char == "\n" then
            executeCommand(buffer)
            buffer = ""
        else
            buffer = buffer .. char
        end
        byte = uart:read()
    end
    Timer.callLater(0.1, readUartLoop)
end

-- Запуск при включении питания
stopMotors()
Timer.callLater(1.0, readUartLoop)
