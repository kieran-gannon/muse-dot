// Binary pipe for one 16 kHz mono stream. No recording or network access.
#include <stdint.h>
#include <stdio.h>
#include <unistd.h>
#include "ww_runner.h"

int main(void) {
    ww_config_t config = {.sample_rate_hz=16000, .sensitivity=WW_SENSITIVITY_DEFAULT};
    ww_runner_t *runner = ww_runner_create(&config);
    if (!runner || !ww_runner_ok(runner)) return 2;
    ww_runner_set_listening(runner, true);
    if (write(1, "R", 1) != 1) return 3;
    uint16_t n;
    int16_t pcm[2048];
    while (fread(&n, sizeof n, 1, stdin) == 1) {
        if (!n || n > 2048 || fread(pcm, sizeof *pcm, n, stdin) != n) return 4;
        char result = ww_runner_feed(runner, pcm, n) == WW_EVENT_WAKE ? '1' : '0';
        if (!ww_runner_ok(runner) || write(1, &result, 1) != 1) return 5;
    }
    ww_runner_destroy(runner);
    return 0;
}
