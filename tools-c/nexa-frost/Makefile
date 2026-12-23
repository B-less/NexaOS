# nexa-frost: built by scripts/build-c-tools.sh in the nexa-rust-apps image.
# glass.h (springs, glass) is shared with Orbit, Deck and Signals.
# frost-test: unit tests with no screen (make test).
PKGS = gdk-3.0 gdk-pixbuf-2.0 cairo
CFLAGS ?= -O2 -g0
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -Wno-unused-function -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fPIE -I../nexa-living
LDFLAGS += -pie -Wl,-z,relro,-z,now
SRC = nexa-frost.c ../nexa-living/json.c

nexa-frost: $(SRC) frost.h glass.h
	$(CC) $(CFLAGS) $(shell pkg-config --cflags $(PKGS)) -o $@ $(SRC) $(LDFLAGS) $(shell pkg-config --libs $(PKGS)) -lm

frost-test: frost-test.c frost.h glass.h
	$(CC) $(CFLAGS) $(shell pkg-config --cflags cairo) -o $@ frost-test.c $(LDFLAGS) $(shell pkg-config --libs cairo) -lm

test: frost-test
	./frost-test

clean:
	rm -f nexa-frost frost-test
