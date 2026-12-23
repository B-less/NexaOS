# nexa-orbit: built by scripts/build-c-tools.sh in the nexa-rust-apps image.
# It also hosts Strata's layer stack (../nexa-strata/hud.c) and Constellation
# (../nexa-constellation/sky.c).
# orbit-test: unit tests for the parts with no screen in them (make test).
PKGS = gtk+-3.0 gtk-layer-shell-0 gio-unix-2.0
CFLAGS ?= -O2 -g0
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fPIE -I../nexa-living -I../nexa-frost -I../nexa-strata -I../nexa-constellation
LDFLAGS += -pie -Wl,-z,relro,-z,now
SRC = nexa-orbit.c model.c wm.c ../nexa-living/json.c ../nexa-strata/hud.c ../nexa-strata/layers.c \
      ../nexa-constellation/sky.c ../nexa-constellation/chart.c ../nexa-constellation/thumbs.c

nexa-orbit: $(SRC) ../nexa-frost/glass.h ../nexa-frost/lens.h model.h wm.h ../nexa-strata/hud.h ../nexa-strata/layers.h ../nexa-constellation/sky.h ../nexa-constellation/chart.h ../nexa-constellation/thumbs.h
	$(CC) $(CFLAGS) $(shell pkg-config --cflags $(PKGS)) -o $@ $(SRC) $(LDFLAGS) $(shell pkg-config --libs $(PKGS)) -lm

orbit-test: orbit-test.c model.c model.h
	$(CC) $(CFLAGS) -o $@ orbit-test.c model.c $(LDFLAGS)

test: orbit-test
	./orbit-test

clean:
	rm -f nexa-orbit orbit-test
