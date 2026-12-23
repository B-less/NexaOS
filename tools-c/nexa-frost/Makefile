# nexa-frost: built by scripts/build-c-tools.sh in the nexa-rust-apps image.
# glass.h (springs, glass) is shared with Orbit, Deck and Signals.
# lens.h: where a panel's glass is, for the lens on Hyprland (Orbit, Deck).
# frost-test, lens-test: unit tests with no screen (make test).
PKGS = gdk-3.0 gdk-pixbuf-2.0 cairo
CFLAGS ?= -O2 -g0
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -Wno-unused-function -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fPIE -I../nexa-living
LDFLAGS += -pie -Wl,-z,relro,-z,now
SRC = nexa-frost.c ../nexa-living/json.c

nexa-frost: $(SRC) frost.h glass.h
	$(CC) $(CFLAGS) $(shell pkg-config --cflags $(PKGS)) -o $@ $(SRC) $(LDFLAGS) $(shell pkg-config --libs $(PKGS)) -lm

frost-test: frost-test.c frost.h glass.h
	$(CC) $(CFLAGS) $(shell pkg-config --cflags cairo) -o $@ frost-test.c $(LDFLAGS) $(shell pkg-config --libs cairo) -lm

lens-test: lens-test.c lens.h
	$(CC) $(CFLAGS) $(shell pkg-config --cflags glib-2.0) -o $@ lens-test.c $(LDFLAGS) $(shell pkg-config --libs glib-2.0) -lpthread -lm

test: frost-test lens-test
	./frost-test
	./lens-test

clean:
	rm -f nexa-frost frost-test lens-test
