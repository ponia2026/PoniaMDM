# ponia-l3run: headless libretro runner used for L3 real runs.
#   make            native build (Linux)
#   make windows    Windows x64 build with mingw-w64 (x86_64-w64-mingw32-gcc)
CFLAGS ?= -O2 -Wall -Wextra
STD = -std=gnu11

ponia-l3run: ponia_l3run.c libretro.h
	$(CC) $(STD) $(CFLAGS) -o $@ ponia_l3run.c -ldl

windows: ponia-l3run.exe
ponia-l3run.exe: ponia_l3run.c libretro.h play_win.h
	x86_64-w64-mingw32-gcc $(STD) $(CFLAGS) -municode -static -o $@ ponia_l3run.c -lwinmm -lgdi32

clean:
	rm -f ponia-l3run ponia-l3run.exe

.PHONY: windows clean
