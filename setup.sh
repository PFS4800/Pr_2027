#!/bin/bash
sudo apt update && sudo apt install -y python3-pip python3-smbus python3-rpi.gpio i2c-tools
pip3 install bluerobotics-ms5837 pi-ina219 w1thermsensor pyserial smbus2 --break-system-packages
sudo raspi-config nonint do_i2c 0
sudo raspi-config nonint do_onewire 0
pip3 install pi-ina226
echo "++++++++++++++++ DONE +++++++++++++++++++"
