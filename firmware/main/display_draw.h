// Drawing into memory, separate from the hardware so it can be tested on a computer.
#pragma once

#include <stdint.h>
#include <string.h>
#include "font8x8.h"

#define SCREEN 240
#define WHITE 0xFFFF
#define BLACK 0x0000

static inline void draw_box(uint16_t *screen, int x, int y, int width, int height, uint16_t color)
{
    for (int row = y; row < y + height; row++) {
        for (int column = x; column < x + width; column++) {
            if (row >= 0 && row < SCREEN && column >= 0 && column < SCREEN) {
                screen[row * SCREEN + column] = color;
            }
        }
    }
}

// Centered text, as large as asked if it fits
static inline void draw_text(uint16_t *screen, int y, int scale, const char *text)
{
    const int length = strlen(text);
    while (scale > 1 && length * 8 * scale > SCREEN) {
        scale--;
    }
    const int left = (SCREEN - length * 8 * scale) / 2;
    for (int i = 0; i < length; i++) {
        const char *glyph = font8x8_basic[text[i] & 0x7F];
        for (int row = 0; row < 8; row++) {
            for (int bit = 0; bit < 8; bit++) {
                if (glyph[row] >> bit & 1) {
                    draw_box(screen, left + (i * 8 + bit) * scale, y + row * scale, scale, scale, BLACK);
                }
            }
        }
    }
}
