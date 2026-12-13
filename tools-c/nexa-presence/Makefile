# nexa-presence: shows that Nexa AI is using the screen (a border, a label,
# and Nexa's own pointer gliding to what it presses). Driven by nexa-screen.
# Built by scripts/build-c-tools.sh in the nexa-rust-apps image.
# presence-test: unit tests for the pointer's movement, no screen (make test).
PKGS = gtk+-3.0 gtk-layer-shell-0
CFLAGS ?= -O2 -g0
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fPIE
LDFLAGS += -pie -Wl,-z,relro,-z,now

nexa-presence: nexa-presence.c motion.c motion.h
	$(CC) $(CFLAGS) $(shell pkg-config --cflags $(PKGS)) -o $@ nexa-presence.c motion.c $(LDFLAGS) $(shell pkg-config --libs $(PKGS)) -lm

presence-test: presence-test.c motion.c motion.h
	$(CC) $(CFLAGS) -o $@ presence-test.c motion.c $(LDFLAGS) -lm

test: presence-test
	./presence-test

clean:
	rm -f nexa-presence presence-test
