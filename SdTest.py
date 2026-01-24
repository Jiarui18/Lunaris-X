from machine import SPI, Pin
import os, time
import sdcard  # uses /lib/sdcard.py

# Your wiring:
# CLK = GPIO18, DO(MISO)=GPIO19, DI(MOSI)=GPIO23, CS=GPIO5

spi = SPI(
    2,  # VSPI on ESP32
    baudrate=4_000_000,
    polarity=0,
    phase=0,
    sck=Pin(18),
    mosi=Pin(23),
    miso=Pin(19),
)

cs = Pin(5, Pin.OUT, value=1)

sd = sdcard.SDCard(spi, cs)

# Mount as FAT filesystem
vfs = os.VfsFat(sd)
os.mount(vfs, "/sd")

with open("/sd/data.txt", "a") as f:
    for i in range(10):
        f.write("{}, {}\n".format(i, time.time()))
        time.sleep(1)

print("Done writing")
