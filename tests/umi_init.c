/* Diagnostic payload for a future isolated user-process test. It has no
 * authority to start services or manage a system. Do not install as launchd. */
#include <unistd.h>

int main(void)
{
    if (getpid() != 1) {
        return 1;
    }
    static const char marker[] = "UMI26 first user process\n";
    (void)write(STDERR_FILENO, marker, sizeof(marker) - 1);
    for (;;) {
        pause();
    }
}
