#!/bin/bash
# One-time setup on Raspberry Pi OS (64-bit, Bookworm). Run: bash setup_pi.sh
set -e
sudo apt update
sudo apt install -y python3-serial python3-gpiozero python3-pip python3-pil i2c-tools
sudo raspi-config nonint do_i2c 0     # turn on I2C (OLED)
sudo raspi-config nonint do_spi 0     # turn on SPI (matrix)
pip install --break-system-packages luma.oled luma.led_matrix
sudo usermod -aG dialout,i2c,spi,gpio "$USER"
echo "Done. Reboot once (sudo reboot), then: i2cdetect -y 1 should show 3c for the OLED."
