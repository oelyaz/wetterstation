// Copy to config.h (ignored by git) and fill in.
#pragma once

#define WIFI_SSID ""
#define WIFI_PASSWORD ""

// Must differ from the weather station's STATIC_IP.
#define STATIC_IP "192.168.1.51"
#define NETMASK "255.255.255.0"

// The server must be in the same subnet, because the display has no gateway. Use its IP, not a hostname.
// 48,000 bytes: 800x480, 1 bit per pixel, row by row, leftmost pixel in the high bit, 1 = white.
#define FRAME_URL "http://192.168.1.10:8000/frame.bin"
