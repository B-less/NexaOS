# nexa-hive, the phone's home: built by scripts/build-c-tools.sh in the
# nexa-rust-apps image. hive-test: unit tests for the parts with no screen.
PKGS = gtk+-3.0 gtk-layer-shell-0 gio-unix-2.0 wayland-client
# The protocol code is generated outside the source tree (as for nexa-locker).
GEN ?= /tmp/nexa-hive-gen
PROTO = input-method-unstable-v2 virtual-keyboard-unstable-v1
PROTO_C = $(PROTO:%=$(GEN)/%.c)
CFLAGS ?= -O2 -g0
CFLAGS += -std=gnu11 -Wall -Wextra -Wno-unused-parameter -D_FORTIFY_SOURCE=2 -fstack-protector-strong -fPIE \
          -I$(GEN) -I../nexa-living -I../nexa-frost -I../nexa-orbit -I../nexa-constellation
LDFLAGS += -pie -Wl,-z,relro,-z,now
SRC = nexa-hive.c model.c typing.c backkey.c ../nexa-orbit/wm.c ../nexa-living/json.c ../nexa-constellation/thumbs.c ../nexa-deck/model.c

nexa-hive: $(SRC) $(PROTO_C) typing.h backkey.h model.h sky.h scene.h ../nexa-frost/glass.h ../nexa-orbit/wm.h ../nexa-constellation/thumbs.h ../nexa-deck/model.h
	$(CC) $(CFLAGS) $(shell pkg-config --cflags $(PKGS)) -o $@ $(SRC) $(PROTO_C) $(LDFLAGS) $(shell pkg-config --libs $(PKGS)) -lm

$(PROTO_C): $(GEN)/%.c: %.xml
	mkdir -p $(GEN)
	wayland-scanner client-header $< $(GEN)/$*-client-protocol.h
	wayland-scanner private-code $< $@

hive-test: hive-test.c model.c model.h
	$(CC) $(CFLAGS) -o $@ hive-test.c model.c $(LDFLAGS) -lm

test: hive-test
	./hive-test $(filter-out %-symbolic.svg,$(wildcard ../../assets/iconset/NexaHexa/scalable/apps/nexa-[a-z]*.svg))

clean:
	rm -f nexa-hive hive-test
