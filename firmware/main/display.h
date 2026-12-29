// The MEMENTO's 240 x 240 screen, used during setup only.
#pragma once

#include <stdbool.h>

// Show how to join the setup network. Returns false if the screen cannot be used.
bool display_setup(const char *title, const char *network, const char *password, const char *address);

void display_message(const char *line1, const char *line2);
