# nexa-hypr: NexaOS's Hyprland plugin. Built by scripts/build-cpp-tools.sh
# in Alpine with hyprland-dev (the same Hyprland and compiler as the image;
# a plugin built against another Hyprland refuses to load).
#   make nexa-hypr.so   the plugin
#   make test           launch.hpp's unit tests (no Hyprland needed)
CXX ?= g++
CXXFLAGS ?= -O2 -g0
CXXFLAGS += -std=c++2b -Wall -Wextra -Wno-unused-parameter -Wno-missing-field-initializers -fPIC -D_FORTIFY_SOURCE=2 -fstack-protector-strong
PKGS = hyprland pixman-1 libdrm

nexa-hypr.so: main.cpp launch.hpp
	$(CXX) $(CXXFLAGS) -shared $(shell pkg-config --cflags $(PKGS)) -o $@ main.cpp -Wl,-z,relro,-z,now

launch-test: launch-test.cpp launch.hpp
	$(CXX) $(CXXFLAGS) -o $@ launch-test.cpp

test: launch-test
	./launch-test

clean:
	rm -f nexa-hypr.so launch-test
