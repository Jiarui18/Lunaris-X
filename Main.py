import struct
import time
import math
import os
from machine import I2C, Pin, UART, SPI

SD_DEBUG = False

log_file = None
_sd_mounted = False
SD_CHECK_INTERVAL_MS = 5000
last_sd_check_ms = 0
_no_sd_printed_this_loop = False


def _mount_sd():
    global _sd_mounted
    if _sd_mounted:
        return True
    try:
        os.stat("/sd")
    except Exception:
        try:
            os.mkdir("/sd")
        except Exception:
            pass
    try:
        from machine import SDCard as HWSDCard
        freqs = (400_000, 1_000_000, 4_000_000)
        for freq in freqs:
            try:
                sd = HWSDCard(
                    slot=2,
                    sck=Pin(18),
                    mosi=Pin(23),
                    miso=Pin(19),
                    cs=Pin(5),
                    freq=freq,
                )
                vfs = os.VfsFat(sd)
                os.mount(vfs, "/sd")
                _sd_mounted = True
                return True
            except Exception as e:
                if SD_DEBUG:
                    print("SD init/mount failed at {} Hz: {}".format(freq, e))
    except Exception:
        pass
    try:
        import sdcard
        spi = SPI(
            2,
            baudrate=4_000_000,
            polarity=0,
            phase=0,
            sck=Pin(18),
            mosi=Pin(23),
            miso=Pin(19),
        )
        cs = Pin(5, Pin.OUT, value=1)
        sd = sdcard.SDCard(spi, cs)
        vfs = os.VfsFat(sd)
        os.mount(vfs, "/sd")
        _sd_mounted = True
        return True
    except Exception as e:
        if SD_DEBUG:
            print("SD fallback init/mount failed: {}".format(e))
        return False


def _open_log():
    global log_file
    try:
        log_file = open("/sd/data.txt", "a")
        return True
    except Exception as e:
        if SD_DEBUG:
            print("SD open failed: {}".format(e))
        log_file = None
        return False


def ensure_sd():
    global last_sd_check_ms
    if log_file:
        return True
    now = time.ticks_ms()
    if time.ticks_diff(now, last_sd_check_ms) < SD_CHECK_INTERVAL_MS:
        return False
    last_sd_check_ms = now
    if _mount_sd():
        return _open_log()
    return False


def _sd_write(line):
    global log_file, _sd_mounted
    if not log_file:
        return False
    try:
        log_file.write(line + "\n")
        log_file.flush()
        return True
    except Exception as e:
        if SD_DEBUG:
            print("SD write error: {}".format(e))
        try:
            log_file.close()
        except Exception:
            pass
        log_file = None
        _sd_mounted = False
        return False


def log(line):
    global _no_sd_printed_this_loop
    print(line)
    if log_file:
        if _sd_write(line):
            return
    if not _no_sd_printed_this_loop:
        print("No sd card so no data written")
        _no_sd_printed_this_loop = True


class BMP280:
    def __init__(self, i2c, addr=0x76, sea_level_pa=101325):
        self.i2c = i2c
        self.addr = addr
        self.sea_level_pa = sea_level_pa
        scan = self.i2c.scan()
        if self.addr not in scan:
            if 0x77 in scan:
                self.addr = 0x77
            else:
                raise OSError("BMP280 not found")
        self._load_calibration()
        self.i2c.writeto_mem(self.addr, 0xF4, b"\x27")
        self.i2c.writeto_mem(self.addr, 0xF5, b"\xA0")

    def _read16(self, reg, signed=False):
        val = int.from_bytes(self.i2c.readfrom_mem(self.addr, reg, 2), "little")
        if signed and val & 0x8000:
            val -= 65536
        return val

    def _read24(self, reg):
        data = self.i2c.readfrom_mem(self.addr, reg, 3)
        return (data[0] << 16) | (data[1] << 8) | data[2]

    def _load_calibration(self):
        self.dig_T1 = self._read16(0x88)
        self.dig_T2 = self._read16(0x8A, True)
        self.dig_T3 = self._read16(0x8C, True)
        self.dig_P1 = self._read16(0x8E)
        self.dig_P2 = self._read16(0x90, True)
        self.dig_P3 = self._read16(0x92, True)
        self.dig_P4 = self._read16(0x94, True)
        self.dig_P5 = self._read16(0x96, True)
        self.dig_P6 = self._read16(0x98, True)
        self.dig_P7 = self._read16(0x9A, True)
        self.dig_P8 = self._read16(0x9C, True)
        self.dig_P9 = self._read16(0x9E, True)

    def _compensate_temp(self, adc_T):
        var1 = (adc_T / 16384.0 - self.dig_T1 / 1024.0) * self.dig_T2
        var2 = ((adc_T / 131072.0 - self.dig_T1 / 8192.0) ** 2) * self.dig_T3
        t_fine = var1 + var2
        temp_c = t_fine / 5120.0
        return temp_c, t_fine

    def _compensate_press(self, adc_P, t_fine):
        var1 = t_fine / 2.0 - 64000.0
        var2 = var1 * var1 * self.dig_P6 / 32768.0
        var2 = var2 + var1 * self.dig_P5 * 2.0
        var2 = var2 / 4.0 + self.dig_P4 * 65536.0
        var1 = (self.dig_P3 * var1 * var1 / 524288.0 + self.dig_P2 * var1) / 524288.0
        var1 = (1.0 + var1 / 32768.0) * self.dig_P1
        if var1 == 0:
            return 0
        p = 1048576.0 - adc_P
        p = (p - var2 / 4096.0) * 6250.0 / var1
        var1 = self.dig_P9 * p * p / 2147483648.0
        var2 = p * self.dig_P8 / 32768.0
        p = p + (var1 + var2 + self.dig_P7) / 16.0
        return p

    def read(self):
        data = self._read24(0xF7)
        adc_P = data >> 4
        data = self._read24(0xFA)
        adc_T = data >> 4
        temp_c, t_fine = self._compensate_temp(adc_T)
        pressure_pa = self._compensate_press(adc_P, t_fine)
        altitude_m = 44330.0 * (1.0 - (pressure_pa / self.sea_level_pa) ** 0.1903)
        return temp_c, pressure_pa, altitude_m


class LSM6DS3:
    WHO_AM_I = 0x0F
    WHO_AM_I_VAL = 0x6A
    CTRL2_G = 0x11
    CTRL1_XL = 0x10
    OUTX_L_G = 0x22
    OUTX_L_A = 0x28

    def __init__(self, i2c, addr=0x6A):
        self.i2c = i2c
        scan = i2c.scan()
        self.addr = addr if addr in scan else 0x6B
        if self.addr not in scan:
            raise OSError("LSM6DS3 not found")
        who = self.i2c.readfrom_mem(self.addr, self.WHO_AM_I, 1)[0]
        if who != self.WHO_AM_I_VAL:
            raise OSError("Unexpected LSM6DS3 WHO_AM_I: 0x%02X" % who)
        self.i2c.writeto_mem(self.addr, self.CTRL2_G, b"\x4C")
        self.i2c.writeto_mem(self.addr, self.CTRL1_XL, b"\x40")
        time.sleep_ms(10)

    def power_down(self):
        try:
            self.i2c.writeto_mem(self.addr, self.CTRL2_G, b"\x00")
            self.i2c.writeto_mem(self.addr, self.CTRL1_XL, b"\x00")
        except Exception:
            pass

    def read_gyro_dps(self):
        raw = self.i2c.readfrom_mem(self.addr, self.OUTX_L_G, 6)
        x_l, x_h, y_l, y_h, z_l, z_h = struct.unpack("<BBBBBB", raw)
        x = struct.unpack("<h", bytes([x_l, x_h]))[0]
        y = struct.unpack("<h", bytes([y_l, y_h]))[0]
        z = struct.unpack("<h", bytes([z_l, z_h]))[0]
        scale = 0.07
        return x * scale, y * scale, z * scale

    def read_accel_g(self):
        raw = self.i2c.readfrom_mem(self.addr, self.OUTX_L_A, 6)
        x_l, x_h, y_l, y_h, z_l, z_h = struct.unpack("<BBBBBB", raw)
        x = struct.unpack("<h", bytes([x_l, x_h]))[0]
        y = struct.unpack("<h", bytes([y_l, y_h]))[0]
        z = struct.unpack("<h", bytes([z_l, z_h]))[0]
        scale = 0.000061
        return x * scale, y * scale, z * scale


def _dm_to_deg(dm, direction):
    if not dm:
        return None
    try:
        dm_val = float(dm)
    except ValueError:
        return None
    degrees = int(dm_val / 100)
    minutes = dm_val - degrees * 100
    decimal = degrees + minutes / 60
    if direction in ("S", "W"):
        decimal = -decimal
    return decimal


def _to_int(val, default=0):
    try:
        return int(val)
    except Exception:
        return default


def parse_nmea(line):
    if not line.startswith("$GP"):
        return None
    parts = line.strip().split(",")
    if parts[0] == "$GPRMC":
        if len(parts) < 8 or parts[2] != "A":
            return None
        lat = _dm_to_deg(parts[3], parts[4])
        lon = _dm_to_deg(parts[5], parts[6])
        try:
            speed_knots = float(parts[7] or 0)
        except Exception:
            speed_knots = 0.0
        speed_kmh = speed_knots * 1.852
        timestamp = parts[1] if len(parts) > 1 else ""
        return {"lat": lat, "lon": lon, "speed_kmh": speed_kmh, "time": timestamp, "fix": True}
    if parts[0] == "$GPGGA":
        if len(parts) < 10 or parts[6] in ("", "0"):
            return None
        lat = _dm_to_deg(parts[2], parts[3])
        lon = _dm_to_deg(parts[4], parts[5])
        sats = _to_int(parts[7], 0)
        hdop = parts[8] if len(parts) > 8 else ""
        altitude = parts[9] if len(parts) > 9 else ""
        return {"lat": lat, "lon": lon, "sats": sats, "hdop": hdop, "alt": altitude, "fix": True}
    return None


def read_gps(uart, timeout_ms=800):
    start = time.ticks_ms()
    while time.ticks_diff(time.ticks_ms(), start) < timeout_ms:
        line = uart.readline()
        if not line:
            continue
        try:
            text = line.decode("ascii", "ignore")
        except Exception:
            continue
        data = parse_nmea(text)
        if data:
            return data
    return None


i2c = I2C(0, sda=Pin(21), scl=Pin(22), freq=400000)
uart_gps = UART(2, baudrate=9600, rx=16, tx=17, timeout=1000, rxbuf=1024)

bmp = None
imu = None

if _mount_sd():
    _open_log()

try:
    bmp = BMP280(i2c)
except Exception as e:
    log("BMP280 init failed: {}".format(e))

try:
    imu = LSM6DS3(i2c)
except Exception as e:
    log("LSM6DS3 init failed: {}".format(e))

ori_x = 0.0
ori_y = 0.0
ori_z = 0.0
last_ms = time.ticks_ms()
imu_fault = False
MAX_DPS = 4000.0
MAX_G = 8.0

while True:
    _no_sd_printed_this_loop = False
    ensure_sd()

    now = time.ticks_ms()
    dt_ms = time.ticks_diff(now, last_ms)
    last_ms = now

    gps_data = read_gps(uart_gps)
    if gps_data and gps_data.get("fix"):
        parts = []
        if gps_data.get("lat") is not None and gps_data.get("lon") is not None:
            parts.append("lat={:.5f} lon={:.5f}".format(gps_data["lat"], gps_data["lon"]))
        if "sats" in gps_data:
            parts.append("sats={}".format(gps_data["sats"]))
        if "hdop" in gps_data and gps_data["hdop"]:
            parts.append("hdop={}".format(gps_data["hdop"]))
        if "alt" in gps_data and gps_data["alt"]:
            parts.append("alt={}m".format(gps_data["alt"]))
        if "speed_kmh" in gps_data:
            parts.append("speed={:.1f} km/h".format(gps_data["speed_kmh"]))
        if "time" in gps_data:
            parts.append("utc={}".format(gps_data["time"]))
        log("GPS | " + " ".join(parts))
    else:
        log("GPS | waiting for fix...")

    if bmp:
        try:
            temp_c, pressure_pa, alt_m = bmp.read()
            log("BMP280 | temp={:.2f}C pressure={:.2f} hPa alt~{:.1f} m".format(temp_c, pressure_pa / 100.0, alt_m))
        except Exception as e:
            log("BMP280 read error: {}".format(e))
    else:
        log("BMP280 | not detected")

    if imu and not imu_fault:
        try:
            gx, gy, gz = imu.read_gyro_dps()
            dt_s = dt_ms / 1000.0
            ori_x = (ori_x + gx * dt_s) % 360.0
            ori_y = (ori_y + gy * dt_s) % 360.0
            ori_z = (ori_z + gz * dt_s) % 360.0
            ax, ay, az = imu.read_accel_g()
            g_total = math.sqrt(ax * ax + ay * ay + az * az)
            if abs(gx) > MAX_DPS or abs(gy) > MAX_DPS or abs(gz) > MAX_DPS or g_total > MAX_G:
                raise ValueError("IMU data out of range")
            log("Gyro | dps x={:.2f} y={:.2f} z={:.2f} | orient x={:.1f} y={:.1f} z={:.1f} deg".format(gx, gy, gz, ori_x, ori_y, ori_z))
            log("Accel | ax={:.3f} ay={:.3f} az={:.3f} g | |g|={:.3f}".format(ax, ay, az, g_total))
        except Exception:
            imu_fault = True
            try:
                imu.power_down()
            except Exception:
                pass
            log("Malfunction Gyro")
    else:
        if imu_fault:
            log("Malfunction Gyro")
        else:
            log("Gyro | not detected")

    log("-" * 50)
    time.sleep(1.5)