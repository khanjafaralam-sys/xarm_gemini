#!/usr/bin/env python3
# encoding: utf-8
"""
Hiwonder Bus Servo Communication Driver — Raspberry Pi 5 Compatible
Uses time.perf_counter() busy-wait for deterministic sub-millisecond TX->RX turnaround.
"""
import os
import time
import ctypes
import serial

LOBOT_SERVO_FRAME_HEADER         = 0x55
LOBOT_SERVO_MOVE_TIME_WRITE      = 1
LOBOT_SERVO_MOVE_TIME_READ       = 2
LOBOT_SERVO_MOVE_TIME_WAIT_WRITE = 7
LOBOT_SERVO_MOVE_TIME_WAIT_READ  = 8
LOBOT_SERVO_MOVE_START           = 11
LOBOT_SERVO_MOVE_STOP            = 12
LOBOT_SERVO_ID_WRITE             = 13
LOBOT_SERVO_ID_READ              = 14
LOBOT_SERVO_ANGLE_OFFSET_ADJUST  = 17
LOBOT_SERVO_ANGLE_OFFSET_WRITE   = 18
LOBOT_SERVO_ANGLE_OFFSET_READ    = 19
LOBOT_SERVO_ANGLE_LIMIT_WRITE    = 20
LOBOT_SERVO_ANGLE_LIMIT_READ     = 21
LOBOT_SERVO_VIN_LIMIT_WRITE      = 22
LOBOT_SERVO_VIN_LIMIT_READ       = 23
LOBOT_SERVO_TEMP_MAX_LIMIT_WRITE = 24
LOBOT_SERVO_TEMP_MAX_LIMIT_READ  = 25
LOBOT_SERVO_TEMP_READ            = 26
LOBOT_SERVO_VIN_READ             = 27
LOBOT_SERVO_POS_READ             = 28
LOBOT_SERVO_OR_MOTOR_MODE_WRITE  = 29
LOBOT_SERVO_OR_MOTOR_MODE_READ   = 30
LOBOT_SERVO_LOAD_OR_UNLOAD_WRITE = 31
LOBOT_SERVO_LOAD_OR_UNLOAD_READ  = 32
LOBOT_SERVO_LED_CTRL_WRITE       = 33
LOBOT_SERVO_LED_CTRL_READ        = 34
LOBOT_SERVO_LED_ERROR_WRITE      = 35
LOBOT_SERVO_LED_ERROR_READ       = 36

rx_pins = (4, 17)
rx_pin = 4
tx_pin = 27  # BCM GPIO 27 (Physical Pin 13) - TX_CON

# 6 bytes at 115200 baud (8N1 = 60 bits) takes 520.8 us on the wire.
# 530 us spin-wait hits the exact window between Pi TX completion and servo RX start.
TX_READ_TURNAROUND_SEC = float(os.environ.get("ARMPI_TX_DELAY", "0.00053"))

_gpio_backend = None
_lgpio_handle = None

try:
    import lgpio
    for chip_idx in (4, 0):
        try:
            _lgpio_handle = lgpio.gpiochip_open(chip_idx)
            for p in rx_pins:
                lgpio.gpio_claim_output(_lgpio_handle, p, 0)
            lgpio.gpio_claim_output(_lgpio_handle, tx_pin, 1)
            _gpio_backend = "lgpio"
            break
        except Exception:
            if _lgpio_handle is not None:
                try:
                    lgpio.gpiochip_close(_lgpio_handle)
                except Exception:
                    pass
                _lgpio_handle = None
except ImportError:
    pass

if _gpio_backend is None:
    import RPi.GPIO as GPIO
    GPIO.setwarnings(False)
    GPIO.setmode(GPIO.BCM)
    _gpio_backend = "rpigpio"


def _busy_wait(duration_sec):
    """Sub-millisecond spin-wait that avoids Linux scheduler sleep overshoot."""
    target = time.perf_counter() + duration_sec
    while time.perf_counter() < target:
        pass


def _write_pin(bcm_pin, value):
    if _gpio_backend == "lgpio":
        lgpio.gpio_write(_lgpio_handle, bcm_pin, int(bool(value)))
    else:
        GPIO.output(bcm_pin, int(bool(value)))


def portInit():
    if _gpio_backend == "lgpio":
        for p in rx_pins:
            try:
                lgpio.gpio_claim_output(_lgpio_handle, p, 0)
            except Exception:
                lgpio.gpio_write(_lgpio_handle, p, 0)
        try:
            lgpio.gpio_claim_output(_lgpio_handle, tx_pin, 1)
        except Exception:
            lgpio.gpio_write(_lgpio_handle, tx_pin, 1)
    else:
        for p in rx_pins:
            GPIO.setup(p, GPIO.OUT, initial=GPIO.LOW)
        GPIO.setup(tx_pin, GPIO.OUT, initial=GPIO.HIGH)


_serial_device = os.environ.get("ARMPI_SERIAL_PORT", "/dev/ttyAMA0")
if not os.path.exists(_serial_device) and os.path.exists("/dev/serial0"):
    _serial_device = "/dev/serial0"

serialHandle = serial.Serial(
    _serial_device,
    baudrate=115200,
    bytesize=serial.EIGHTBITS,
    parity=serial.PARITY_NONE,
    stopbits=serial.STOPBITS_ONE,
    timeout=0.02,
    xonxoff=False,
    rtscts=False,
    dsrdtr=False,
)

portInit()


def portWrite():
    _write_pin(tx_pin, 1)
    for p in rx_pins:
        _write_pin(p, 0)


def portRead():
    for p in rx_pins:
        _write_pin(p, 1)
    _write_pin(tx_pin, 0)


def portRest():
    time.sleep(0.1)
    serialHandle.close()
    for p in rx_pins:
        _write_pin(p, 1)
    _write_pin(tx_pin, 1)
    serialHandle.open()
    time.sleep(0.1)


def checksum(buf):
    total = 0x00
    for b in buf:
        total += b
    total = total - 0x55 - 0x55
    total = ~total
    return total & 0xFF


def serial_serro_wirte_cmd(id=None, w_cmd=None, dat1=None, dat2=None):
    portWrite()
    buf = bytearray(b'\x55\x55')
    buf.append(id)

    if dat1 is None and dat2 is None:
        buf.append(3)
    elif dat1 is not None and dat2 is None:
        buf.append(4)
    elif dat1 is not None and dat2 is not None:
        buf.append(7)

    buf.append(w_cmd)

    if dat1 is None and dat2 is None:
        pass
    elif dat1 is not None and dat2 is None:
        buf.append(dat1 & 0xFF)
    elif dat1 is not None and dat2 is not None:
        buf.extend([(0xFF & dat1), (0xFF & (dat1 >> 8))])
        buf.extend([(0xFF & dat2), (0xFF & (dat2 >> 8))])

    buf.append(checksum(buf))
    serialHandle.write(buf)
    _busy_wait(len(buf) * 0.000090)


def serial_servo_read_cmd(id=None, r_cmd=None):
    portWrite()
    serialHandle.reset_input_buffer()
    buf = bytearray(b'\x55\x55')
    buf.append(id)
    buf.append(3)
    buf.append(r_cmd)
    buf.append(checksum(buf))
    serialHandle.write(buf)
    _busy_wait(TX_READ_TURNAROUND_SEC)
    portRead()


def serial_servo_get_rmsg(cmd):
    portRead()
    time.sleep(0.005)
    count = serialHandle.inWaiting()
    if count != 0:
        recv_data = serialHandle.read(count)
        try:
            # Scan for valid 0x55 0x55 frame header
            for offset in range(max(0, len(recv_data) - 5)):
                if recv_data[offset] == 0x55 and recv_data[offset + 1] == 0x55:
                    frame = recv_data[offset:]
                    if len(frame) >= 6 and frame[4] == cmd:
                        dat_len = frame[3]
                        serialHandle.reset_input_buffer()
                        if dat_len == 4:
                            return ctypes.c_int8(frame[5]).value
                        elif dat_len == 5 and len(frame) >= 7:
                            pos = 0xFFFF & (frame[5] | (0xFF00 & (frame[6] << 8)))
                            return ctypes.c_int16(pos).value
                        elif dat_len == 7 and len(frame) >= 9:
                            pos1 = 0xFFFF & (frame[5] | (0xFF00 & (frame[6] << 8)))
                            pos2 = 0xFFFF & (frame[7] | (0xFF00 & (frame[8] << 8)))
                            return ctypes.c_int16(pos1).value, ctypes.c_int16(pos2).value
            return None
        except BaseException:
            return None
    else:
        serialHandle.reset_input_buffer()
        return None
