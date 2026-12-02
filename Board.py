#!/usr/bin/env python3
# encoding: utf-8
"""
Hiwonder Raspberry Pi Expansion Board SDK (Board.py) — Raspberry Pi 5 Compatible
"""
import os
import sys
import time

_SDK_DIR = os.path.dirname(os.path.abspath(__file__))
if _SDK_DIR not in sys.path:
    sys.path.append(_SDK_DIR)

from BusServoCmd import *
from smbus2 import SMBus, i2c_msg

if sys.version_info.major == 2:
    print('Please run this program with python3!')
    sys.exit(0)

__ADC_BAT_ADDR   = 0
__SERVO_ADDR     = 21
__MOTOR_ADDR     = 31
__SERVO_ADDR_CMD = 40

__motor_speed = [0, 0, 0, 0]
__servo_angle = [0, 0, 0, 0, 0, 0]
__servo_pulse = [0, 0, 0, 0, 0, 0]
__i2c = 1
__i2c_addr = 0x7A

__BUZZER_BCM_PIN = 6
__BUZZER_BOARD_PIN = 31


def _setup_buzzer():
    try:
        if '_gpio_backend' in globals() and _gpio_backend == "lgpio" and _lgpio_handle is not None:
            lgpio.gpio_claim_output(_lgpio_handle, __BUZZER_BCM_PIN, 0)
            return "lgpio"
    except Exception:
        pass
    try:
        import RPi.GPIO as GPIO
        GPIO.setwarnings(False)
        mode = GPIO.getmode()
        if mode is None:
            GPIO.setmode(GPIO.BCM)
            mode = GPIO.BCM
        pin = __BUZZER_BCM_PIN if mode == GPIO.BCM else __BUZZER_BOARD_PIN
        GPIO.setup(pin, GPIO.OUT, initial=GPIO.LOW)
        return ("rpigpio", GPIO, pin)
    except Exception as e:
        print(f"[Board] Warning: Buzzer GPIO init skipped ({e})")
        return None


_buzzer_handle = _setup_buzzer()

__RGB_COUNT = 2
__RGB_PIN = 18
__RGB_FREQ_HZ = 800000
__RGB_DMA = 10
__RGB_BRIGHTNESS = 120
__RGB_CHANNEL = 0
__RGB_INVERT = False


def PixelColor(r, g, b, w=0):
    return (w << 24) | (r << 16) | (g << 8) | b


class _DummyPixelStrip:
    def __init__(self, count):
        self._count = count
        self._pixels = [0] * count

    def begin(self):
        pass

    def numPixels(self):
        return self._count

    def setPixelColor(self, i, color):
        if 0 <= i < self._count:
            self._pixels[i] = color

    def setPixelColorRGB(self, i, r, g, b, w=0):
        self.setPixelColor(i, PixelColor(r, g, b, w))

    def show(self):
        pass


try:
    from rpi_ws281x import PixelStrip
    from rpi_ws281x import Color as PixelColor
    RGB = PixelStrip(
        __RGB_COUNT, __RGB_PIN, __RGB_FREQ_HZ,
        __RGB_DMA, __RGB_INVERT, __RGB_BRIGHTNESS, __RGB_CHANNEL
    )
    RGB.begin()
    for i in range(RGB.numPixels()):
        RGB.setPixelColor(i, PixelColor(0, 0, 0))
        RGB.show()
except Exception:
    RGB = _DummyPixelStrip(__RGB_COUNT)


def setMotor(index, speed):
    if index < 1 or index > 4:
        raise AttributeError("Invalid motor num: %d" % index)
    index = index - 1
    speed = 100 if speed > 100 else speed
    speed = -100 if speed < -100 else speed
    speed = -speed
    reg = __MOTOR_ADDR + index
    with SMBus(__i2c) as bus:
        msg = i2c_msg.write(__i2c_addr, [reg, speed.to_bytes(1, 'little', signed=True)[0]])
        bus.i2c_rdwr(msg)
        __motor_speed[index] = speed
    return __motor_speed[index]


def getMotor(index):
    if index < 1 or index > 4:
        raise AttributeError("Invalid motor num: %d" % index)
    index = index - 1
    return __motor_speed[index]


def setPWMServoAngle(servo_id, angle):
    if servo_id < 1 or servo_id > 6:
        raise AttributeError("Invalid Servo ID: %d" % servo_id)
    index = servo_id - 1
    angle = 180 if angle > 180 else angle
    angle = 0 if angle < 0 else angle
    reg = __SERVO_ADDR + index
    with SMBus(__i2c) as bus:
        msg = i2c_msg.write(__i2c_addr, [reg, angle])
        bus.i2c_rdwr(msg)
        __servo_angle[index] = angle
        __servo_pulse[index] = int(((200 * angle) / 9) + 500)
    return __servo_angle[index]


def setPWMServoPulse(servo_id, pulse=1500, use_time=1000):
    if servo_id < 1 or servo_id > 6:
        raise AttributeError("Invalid Servo ID: %d" % servo_id)
    index = servo_id - 1
    pulse = 500 if pulse < 500 else pulse
    pulse = 2500 if pulse > 2500 else pulse
    use_time = 0 if use_time < 0 else use_time
    use_time = 30000 if use_time > 30000 else use_time
    buf = (
        [__SERVO_ADDR_CMD, 1]
        + list(use_time.to_bytes(2, 'little'))
        + [servo_id]
        + list(pulse.to_bytes(2, 'little'))
    )
    with SMBus(__i2c) as bus:
        msg = i2c_msg.write(__i2c_addr, buf)
        bus.i2c_rdwr(msg)
        __servo_pulse[index] = pulse
        __servo_angle[index] = int((pulse - 500) * 0.09)
    return __servo_pulse[index]


def getPWMServoAngle(servo_id):
    if servo_id < 1 or servo_id > 6:
        raise AttributeError("Invalid Servo ID: %d" % servo_id)
    index = servo_id - 1
    return __servo_angle[index]


def getPWMServoPulse(servo_id):
    if servo_id < 1 or servo_id > 6:
        raise AttributeError("Invalid Servo ID: %d" % servo_id)
    index = servo_id - 1
    return __servo_pulse[index]


def getBattery():
    ret = 0
    with SMBus(__i2c) as bus:
        msg = i2c_msg.write(__i2c_addr, [__ADC_BAT_ADDR])
        bus.i2c_rdwr(msg)
        read = i2c_msg.read(__i2c_addr, 2)
        bus.i2c_rdwr(read)
        ret = int.from_bytes(bytes(list(read)), 'little')
    return ret


def setBuzzer(new_state):
    if _buzzer_handle == "lgpio":
        lgpio.gpio_write(_lgpio_handle, __BUZZER_BCM_PIN, int(bool(new_state)))
    elif isinstance(_buzzer_handle, tuple) and _buzzer_handle[0] == "rpigpio":
        _, GPIO_mod, pin = _buzzer_handle
        GPIO_mod.output(pin, int(bool(new_state)))


def setBusServoID(oldid, newid):
    serial_serro_wirte_cmd(oldid, LOBOT_SERVO_ID_WRITE, newid)


def getBusServoID(id=None):
    count = 0
    while True:
        if id is None:
            serial_servo_read_cmd(0xFE, LOBOT_SERVO_ID_READ)
        else:
            serial_servo_read_cmd(id, LOBOT_SERVO_ID_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_ID_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


def setBusServoPulse(id, pulse, use_time):
    pulse = 0 if pulse < 0 else pulse
    pulse = 1000 if pulse > 1000 else pulse
    use_time = 0 if use_time < 0 else use_time
    use_time = 30000 if use_time > 30000 else use_time
    serial_serro_wirte_cmd(id, LOBOT_SERVO_MOVE_TIME_WRITE, pulse, use_time)


def stopBusServo(id=None):
    serial_serro_wirte_cmd(id, LOBOT_SERVO_MOVE_STOP)


def setBusServoDeviation(id, d=0):
    serial_serro_wirte_cmd(id, LOBOT_SERVO_ANGLE_OFFSET_ADJUST, d)


def saveBusServoDeviation(id):
    serial_serro_wirte_cmd(id, LOBOT_SERVO_ANGLE_OFFSET_WRITE)


time_out = 50


def getBusServoDeviation(id):
    count = 0
    while True:
        serial_servo_read_cmd(id, LOBOT_SERVO_ANGLE_OFFSET_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_ANGLE_OFFSET_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


def setBusServoAngleLimit(id, low, high):
    serial_serro_wirte_cmd(id, LOBOT_SERVO_ANGLE_LIMIT_WRITE, low, high)


def getBusServoAngleLimit(id):
    count = 0
    while True:
        serial_servo_read_cmd(id, LOBOT_SERVO_ANGLE_LIMIT_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_ANGLE_LIMIT_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


def setBusServoVinLimit(id, low, high):
    serial_serro_wirte_cmd(id, LOBOT_SERVO_VIN_LIMIT_WRITE, low, high)


def getBusServoVinLimit(id):
    count = 0
    while True:
        serial_servo_read_cmd(id, LOBOT_SERVO_VIN_LIMIT_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_VIN_LIMIT_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


def setBusServoMaxTemp(id, m_temp):
    serial_serro_wirte_cmd(id, LOBOT_SERVO_TEMP_MAX_LIMIT_WRITE, m_temp)


def getBusServoTempLimit(id):
    count = 0
    while True:
        serial_servo_read_cmd(id, LOBOT_SERVO_TEMP_MAX_LIMIT_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_TEMP_MAX_LIMIT_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


def getBusServoPulse(id):
    count = 0
    while True:
        serial_servo_read_cmd(id, LOBOT_SERVO_POS_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_POS_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


def getBusServoTemp(id):
    count = 0
    while True:
        serial_servo_read_cmd(id, LOBOT_SERVO_TEMP_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_TEMP_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


def getBusServoVin(id):
    count = 0
    while True:
        serial_servo_read_cmd(id, LOBOT_SERVO_VIN_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_VIN_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


def restBusServoPulse(oldid):
    setBusServoDeviation(oldid, 0)
    time.sleep(0.1)
    serial_serro_wirte_cmd(oldid, LOBOT_SERVO_MOVE_TIME_WRITE, 500, 100)


def unloadBusServo(id):
    serial_serro_wirte_cmd(id, LOBOT_SERVO_LOAD_OR_UNLOAD_WRITE, 0)


def getBusServoLoadStatus(id):
    count = 0
    while True:
        serial_servo_read_cmd(id, LOBOT_SERVO_LOAD_OR_UNLOAD_READ)
        msg = serial_servo_get_rmsg(LOBOT_SERVO_LOAD_OR_UNLOAD_READ)
        count += 1
        if msg is not None:
            return msg
        time.sleep(0.0015)
        if count > 5:
            return None


setBuzzer(0)
