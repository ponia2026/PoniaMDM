/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (C) 2026 Equuleus Works
 *
 * ponia-l3run: loads one libretro core and one game, runs it without a window for a fixed number of
 * frames and says whether the core accepted the game and ran it to the end.
 *
 *   ponia-l3run <core library> <game file> [--system-dir DIR] [--save-dir DIR] [--frames N]
 *               [--option key=value ...]   core options; every other option keeps the core's default
 *               [--stop-at-changes N]      stop at a whole second once the picture changed N times (0 = run all frames)
               [--snapshot DIR]           save s1, s3, s6, s9, s12, s15 (seconds reached) and last (final frame) as .bmp into DIR
 *
 * Output on stdout, one JSON object per line:
 *   {"stage":"core_init"} ... progress lines, so a caller that has to kill a stuck run knows how far it got
 *   {"result":"ok", ...}      the last line: result, fail_stage, reason, frames, evidence, first_frame_ms,
 *                             changes, core_build
 *
 * What a run is (PoniaIdent METADATA.md section 5):
 *   ok       the core accepted the game and all the requested frames ran to the end
 *   fails    the core refused the game (the load call failed, or the core reported missing or wrong
 *            files); a core that stops before the frames are done ends the process without a last line
 *   none     no run: the core library could not be loaded itself, or the game file could not be read
 * Picture and sound are not judged. `evidence` ("moving", "still", "black") only says what the picture
 * did, for a person who wants to look; it never changes the result. No audio and no input are produced.
 * Wall-clock limits belong to the caller.
 */
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "libretro.h"

#ifdef _WIN32
#include <windows.h>
typedef HMODULE lib_t;
#else
#include <dlfcn.h>
#include <time.h>
typedef void *lib_t;
#endif

#define MIN_FRAMES 30
#define DEFAULT_FRAMES 600
#define MOVING_CHANGES 30      /* picture changes that make the evidence "moving" */

static unsigned pixel_format = RETRO_PIXEL_FORMAT_0RGB1555;
static const char *system_dir = ".";
static const char *save_dir = ".";

#define MAX_OPTIONS 32
static const char *option_keys[MAX_OPTIONS];
static const char *option_values[MAX_OPTIONS];
static int option_count;

static int add_option(char *pair) {
    char *eq = strchr(pair, '=');
    if (!eq || eq == pair || option_count >= MAX_OPTIONS) return 0;
    *eq = 0;
    option_keys[option_count] = pair;
    option_values[option_count] = eq + 1;
    ++option_count;
    return 1;
}

/* Defaults the core declares with SET_VARIABLES ("Description; first|second|..."): the first value. */
#define MAX_DEFAULTS 512
static char *default_keys[MAX_DEFAULTS];
static char *default_values[MAX_DEFAULTS];
static int default_count;

static void set_variables(const struct retro_variable *vars) {
    for (; vars && vars->key && default_count < MAX_DEFAULTS; ++vars) {
        const char *v = vars->value ? strchr(vars->value, ';') : NULL;
        if (!v) continue;
        ++v;
        while (*v == ' ') ++v;
        size_t n = strcspn(v, "|");
        char *value = (char *)malloc(n + 1);
        char *key = (char *)malloc(strlen(vars->key) + 1);
        if (!value || !key) { free(value); free(key); return; }
        memcpy(value, v, n);
        value[n] = 0;
        strcpy(key, vars->key);
        default_keys[default_count] = key;
        default_values[default_count] = value;
        ++default_count;
    }
}

static bool get_variable(struct retro_variable *var) {
    if (!var || !var->key) return false;
    for (int i = 0; i < option_count; ++i) {
        if (!strcmp(option_keys[i], var->key)) {
            var->value = option_values[i];
            return true;
        }
    }
    for (int i = 0; i < default_count; ++i) {
        if (!strcmp(default_keys[i], var->key)) {
            var->value = default_values[i];
            return true;
        }
    }
    return false;
}

static unsigned long frames_run;
static long first_visible_frame = -1;
static unsigned long changes;
static long first_change_frame = -1;
static uint64_t last_hash;
static int have_last;

static void emit(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stdout, fmt, ap);
    va_end(ap);
    fputc('\n', stdout);
    fflush(stdout);
}

static void json_string(char *out, size_t cap, const char *in) {
    size_t n = 0;
    for (; in && *in && n + 7 < cap; ++in) {
        unsigned char c = (unsigned char)*in;
        if (c == '"' || c == '\\') { out[n++] = '\\'; out[n++] = (char)c; }
        else if (c < 0x20) { n += (size_t)snprintf(out + n, cap - n, "\\u%04x", c); }
        else out[n++] = (char)c;
    }
    out[n] = 0;
}

static void stage(const char *name) { emit("{\"stage\":\"%s\"}", name); }

static char core_message[200];   /* first message in which the core reported missing or wrong files */

/* The core is never unloaded: some cores crash or hang on shutdown, and nothing is left to do. On Windows a normal
 * exit would still run the detach routine of every loaded library, so the process is terminated directly. */
static __attribute__((noreturn)) void leave(void) {
    fflush(stdout);
#ifdef _WIN32
    TerminateProcess(GetCurrentProcess(), 0);
#endif
    _Exit(0);
}

static void finish(const char *result, const char *fail_stage, double fps, const char *core_build) {
    char build[160], note[420];
    json_string(build, sizeof build, core_build ? core_build : "");
    json_string(note, sizeof note, core_message);
    long ms = first_visible_frame >= 0 && fps > 0 ? (long)(first_visible_frame * 1000.0 / fps) : -1;
    const char *evidence = first_visible_frame < 0 ? "black" : changes >= MOVING_CHANGES ? "moving" : "still";
    emit("{\"result\":\"%s\",\"fail_stage\":\"%s\",\"reason\":\"%s\",\"frames\":%lu,\"evidence\":\"%s\","
         "\"first_frame_ms\":%ld,\"changes\":%lu,\"core_build\":\"%s\"}",
         result, fail_stage ? fail_stage : "", note, frames_run, evidence, ms, changes, build);
}

/* ---- loading the library, with UTF-8 paths on Windows ---------------------------------------- */

#ifdef _WIN32
static wchar_t *widen(const char *s) {
    int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, NULL, 0);
    wchar_t *w = (wchar_t *)malloc(sizeof(wchar_t) * (size_t)(n > 0 ? n : 1));
    if (n > 0) MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n); else w[0] = 0;
    return w;
}
static char *narrow(const wchar_t *w) {
    int n = WideCharToMultiByte(CP_UTF8, 0, w, -1, NULL, 0, NULL, NULL);
    char *s = (char *)malloc((size_t)(n > 0 ? n : 1));
    if (n > 0) WideCharToMultiByte(CP_UTF8, 0, w, -1, s, n, NULL, NULL); else s[0] = 0;
    return s;
}
static lib_t lib_open(const char *path) {
    wchar_t *w = widen(path);
    lib_t h = LoadLibraryW(w);
    free(w);
    return h;
}
static void *lib_sym(lib_t h, const char *name) { return (void *)GetProcAddress(h, name); }
static FILE *open_utf8_mode(const char *path, const wchar_t *mode) {
    wchar_t *w = widen(path);
    FILE *f = _wfopen(w, mode);
    free(w);
    return f;
}
static FILE *open_utf8(const char *path) { return open_utf8_mode(path, L"rb"); }
static FILE *create_utf8(const char *path) { return open_utf8_mode(path, L"wb"); }
#else
static lib_t lib_open(const char *path) { return dlopen(path, RTLD_NOW | RTLD_LOCAL); }
static void *lib_sym(lib_t h, const char *name) { return dlsym(h, name); }
static FILE *open_utf8(const char *path) { return fopen(path, "rb"); }
static FILE *create_utf8(const char *path) { return fopen(path, "wb"); }
#endif

static int play_mode;                                         /* --play: a window with picture and sound */
static const char *play_title;
#include "play_win.h"

/* ---- snapshots: four frames saved as 24-bit BMP for a person to look at ----------------------- */

static const char *snapshot_dir;
#define SNAP_COUNT 6
static const unsigned snap_secs[SNAP_COUNT] = {1, 3, 6, 9, 12, 15};
static const char *const snap_name[SNAP_COUNT] = {"s1", "s3", "s6", "s9", "s12", "s15"};
static unsigned long snap_at[SNAP_COUNT];                     /* 0-based frame numbers of those pictures */
static long last_snap = -1;                                   /* frame number of the latest timed picture */
static unsigned long stop_changes;                            /* stop early at a whole second after this many changes */
static uint8_t *last_frame;                                   /* latest frame, packed, in the core's format */
static unsigned last_w, last_h;

static void rgb_of(const uint8_t *p, uint8_t *r, uint8_t *g, uint8_t *b) {
    if (pixel_format == RETRO_PIXEL_FORMAT_XRGB8888) {
        uint32_t v = *(const uint32_t *)p;
        *r = (uint8_t)(v >> 16); *g = (uint8_t)(v >> 8); *b = (uint8_t)v;
    } else if (pixel_format == RETRO_PIXEL_FORMAT_RGB565) {
        uint16_t v = *(const uint16_t *)p;
        *r = (uint8_t)(((v >> 11) & 31) * 255 / 31); *g = (uint8_t)(((v >> 5) & 63) * 255 / 63);
        *b = (uint8_t)((v & 31) * 255 / 31);
    } else {
        uint16_t v = *(const uint16_t *)p;
        *r = (uint8_t)(((v >> 10) & 31) * 255 / 31); *g = (uint8_t)(((v >> 5) & 31) * 255 / 31);
        *b = (uint8_t)((v & 31) * 255 / 31);
    }
}

static void put32(uint8_t *p, uint32_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24); }

static void write_bmp(const char *name, const uint8_t *data, unsigned width, unsigned height, size_t pitch) {
    if (!snapshot_dir || !data || !width || !height) return;
    char path[4096];
    snprintf(path, sizeof path, "%s/%s.bmp", snapshot_dir, name);
    FILE *f = create_utf8(path);
    if (!f) return;
    const unsigned bpp = pixel_format == RETRO_PIXEL_FORMAT_XRGB8888 ? 4 : 2;
    const uint32_t stride = (width * 3 + 3) & ~3u;
    uint8_t head[54] = {'B', 'M'};
    put32(head + 2, 54 + stride * height);
    put32(head + 10, 54);
    put32(head + 14, 40);
    put32(head + 18, width);
    put32(head + 22, height);
    head[26] = 1;
    head[28] = 24;
    put32(head + 34, stride * height);
    fwrite(head, 1, sizeof head, f);
    uint8_t *line = (uint8_t *)calloc(stride, 1);
    for (unsigned y = height; line && y-- > 0;) {            /* BMP rows run bottom to top */
        const uint8_t *src = data + (size_t)y * pitch;
        for (unsigned x = 0; x < width; ++x) {
            uint8_t r, g, b;
            rgb_of(src + (size_t)x * bpp, &r, &g, &b);
            line[x * 3] = b; line[x * 3 + 1] = g; line[x * 3 + 2] = r;
        }
        fwrite(line, 1, stride, f);
    }
    free(line);
    fclose(f);
}

static void keep_frame(const void *data, unsigned width, unsigned height, size_t pitch) {
    const unsigned bpp = pixel_format == RETRO_PIXEL_FORMAT_XRGB8888 ? 4 : 2;
    const size_t row = (size_t)width * bpp;
    if (width != last_w || height != last_h) {
        free(last_frame);
        last_frame = (uint8_t *)malloc(row * height);
        last_w = last_frame ? width : 0;
        last_h = last_frame ? height : 0;
    }
    if (!last_frame) return;
    for (unsigned y = 0; y < height; ++y)
        memcpy(last_frame + (size_t)y * row, (const uint8_t *)data + (size_t)y * pitch, row);
}

/* ---- frontend callbacks --------------------------------------------------------------------- */

/* A message in which a core says files are missing or wrong. Cores word it differently; these are the
 * phrases the cores PoniaMDM ships use (FBNeo: "ROM ... is required"; MAME: "... NOT FOUND",
 * "Required files are missing"). */
static int reports_missing_files(const char *text) {
    static const char *const phrases[] = {" is required", "NOT FOUND", "Required files are missing",
                                          "files are missing", "WRONG CHECKSUMS", "WRONG LENGTH"};
    for (size_t i = 0; i < sizeof phrases / sizeof *phrases; ++i)
        if (strstr(text, phrases[i])) return 1;
    return 0;
}

static void log_cb(enum retro_log_level level, const char *fmt, ...) {
    char text[1024];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(text, sizeof text, fmt, ap);
    va_end(ap);
    fprintf(stderr, "[core %d] %s", (int)level, text);
    if (!core_message[0] && reports_missing_files(text)) {
        size_t n = strcspn(text, "\r\n");
        if (n >= sizeof core_message) n = sizeof core_message - 1;
        memcpy(core_message, text, n);
        core_message[n] = 0;
    }
}

static bool environment(unsigned cmd, void *data) {
    switch (cmd) {
    case RETRO_ENVIRONMENT_SET_PIXEL_FORMAT: {
        unsigned f = *(const unsigned *)data;
        if (f > RETRO_PIXEL_FORMAT_RGB565) return false;
        pixel_format = f;
        return true;
    }
    case RETRO_ENVIRONMENT_GET_SYSTEM_DIRECTORY: *(const char **)data = system_dir; return true;
    case RETRO_ENVIRONMENT_GET_SAVE_DIRECTORY: *(const char **)data = save_dir; return true;
    case RETRO_ENVIRONMENT_GET_CAN_DUPE: *(bool *)data = true; return true;
    case RETRO_ENVIRONMENT_GET_LOG_INTERFACE: ((struct retro_log_callback *)data)->log = log_cb; return true;
    case RETRO_ENVIRONMENT_GET_VARIABLE: return get_variable((struct retro_variable *)data);
    case RETRO_ENVIRONMENT_GET_VARIABLE_UPDATE: *(bool *)data = false; return true;
    case RETRO_ENVIRONMENT_SET_VARIABLES:
        set_variables((const struct retro_variable *)data);
        return true;
    case RETRO_ENVIRONMENT_SET_CORE_OPTIONS_DISPLAY:
    case RETRO_ENVIRONMENT_SET_INPUT_DESCRIPTORS:
    case RETRO_ENVIRONMENT_SET_CONTROLLER_INFO:
    case RETRO_ENVIRONMENT_SET_SUPPORT_NO_GAME:
    case RETRO_ENVIRONMENT_SET_GEOMETRY:
    case RETRO_ENVIRONMENT_SET_PERFORMANCE_LEVEL:
        return true;
    case RETRO_ENVIRONMENT_GET_CORE_OPTIONS_VERSION: *(unsigned *)data = 0; return true;
    case RETRO_ENVIRONMENT_GET_AUDIO_VIDEO_ENABLE: *(int *)data = play_mode ? 3 : 1; return true;   /* video only unless played */
    default: return false;                                    /* hardware rendering is refused */
    }
}

static int pixel_visible(const uint8_t *p) {
    switch (pixel_format) {
    case RETRO_PIXEL_FORMAT_XRGB8888: return (*(const uint32_t *)p & 0x00FFFFFFu) > 0x00101010u;
    case RETRO_PIXEL_FORMAT_RGB565: return (*(const uint16_t *)p & 0xFFFFu) != 0;
    default: return (*(const uint16_t *)p & 0x7FFFu) != 0;
    }
}

static void video_refresh(const void *data, unsigned width, unsigned height, size_t pitch) {
    if (!data || !width || !height) return;                   /* a duplicated frame changes nothing */
    if (play_mode) { play_present(data, width, height, pitch); return; }
    const unsigned bpp = pixel_format == RETRO_PIXEL_FORMAT_XRGB8888 ? 4 : 2;
    const size_t row = (size_t)width * bpp;
    uint64_t hash = 1469598103934665603ull;                   /* FNV-1a over the visible part */
    int visible = 0;
    for (unsigned y = 0; y < height; ++y) {
        const uint8_t *line = (const uint8_t *)data + (size_t)y * pitch;
        for (size_t i = 0; i < row; ++i) { hash ^= line[i]; hash *= 1099511628211ull; }
        if (!visible) {
            for (unsigned x = 0; x < width; x += 4)
                if (pixel_visible(line + (size_t)x * bpp)) { visible = 1; break; }
        }
    }
    if (visible && first_visible_frame < 0) first_visible_frame = (long)frames_run;
    if (have_last && hash != last_hash && first_visible_frame >= 0) {
        if (!changes) first_change_frame = (long)frames_run;
        ++changes;
    }
    last_hash = hash;
    have_last = 1;
    if (snapshot_dir) {
        for (int k = 0; k < SNAP_COUNT; ++k)
            if (frames_run == snap_at[k]) {
                write_bmp(snap_name[k], (const uint8_t *)data, width, height, pitch);
                last_snap = (long)frames_run;
            }
        keep_frame(data, width, height, pitch);
    }
}

static void audio_sample(int16_t l, int16_t r) { if (play_mode) { int16_t s[2] = {l, r}; play_audio(s, 1); } }
static size_t audio_batch(const int16_t *d, size_t frames) { if (play_mode) play_audio(d, frames); return frames; }
static void input_poll(void) {}
static int16_t input_state(unsigned port, unsigned device, unsigned index, unsigned id) {
    (void)port; (void)device; (void)index; (void)id;
    return 0;
}

/* ---- main ----------------------------------------------------------------------------------- */

#define SYM(name) p_##name = (typeof(p_##name))lib_sym(lib, #name)

static int run(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: ponia-l3run <core> <game> [--system-dir DIR] [--save-dir DIR] [--frames N]\n");
        return 2;
    }
    setvbuf(stderr, NULL, _IONBF, 0);                         /* the log survives a killed run */
    const char *core_path = argv[1], *game_path = argv[2];
    long frames_wanted = DEFAULT_FRAMES;
    for (int i = 3; i < argc; ++i) {
        if (!strcmp(argv[i], "--play")) { play_mode = 1; continue; }
        if (i + 1 >= argc) break;
        if (!strcmp(argv[i], "--title")) { play_title = argv[++i]; continue; }
        if (!strcmp(argv[i], "--system-dir")) system_dir = argv[i + 1];
        else if (!strcmp(argv[i], "--save-dir")) save_dir = argv[i + 1];
        else if (!strcmp(argv[i], "--frames")) frames_wanted = atol(argv[i + 1]);
        else if (!strcmp(argv[i], "--snapshot")) snapshot_dir = argv[i + 1];
        else if (!strcmp(argv[i], "--stop-at-changes")) stop_changes = (unsigned long)atol(argv[i + 1]);
        else if (!strcmp(argv[i], "--option") && !add_option(argv[i + 1])) {
            fprintf(stderr, "--option needs key=value (at most %d)\n", MAX_OPTIONS);
            return 2;
        }
        ++i;                                                  /* the value of the option */
    }
    if (frames_wanted < MIN_FRAMES) frames_wanted = MIN_FRAMES;

    stage("core_init");
    lib_t lib = lib_open(core_path);
    if (!lib) { finish("none", "core_init", 0, NULL); leave(); }       /* the core itself could not be loaded */

    void (*p_retro_set_environment)(retro_environment_t);
    void (*p_retro_set_video_refresh)(retro_video_refresh_t);
    void (*p_retro_set_audio_sample)(retro_audio_sample_t);
    void (*p_retro_set_audio_sample_batch)(retro_audio_sample_batch_t);
    void (*p_retro_set_input_poll)(retro_input_poll_t);
    void (*p_retro_set_input_state)(retro_input_state_t);
    void (*p_retro_init)(void);
    void (*p_retro_get_system_info)(struct retro_system_info *);
    void (*p_retro_get_system_av_info)(struct retro_system_av_info *);
    bool (*p_retro_load_game)(const struct retro_game_info *);
    void (*p_retro_run)(void);
    SYM(retro_set_environment); SYM(retro_set_video_refresh); SYM(retro_set_audio_sample);
    SYM(retro_set_audio_sample_batch); SYM(retro_set_input_poll); SYM(retro_set_input_state);
    SYM(retro_init); SYM(retro_get_system_info); SYM(retro_get_system_av_info);
    SYM(retro_load_game); SYM(retro_run);
    if (!p_retro_set_environment || !p_retro_init || !p_retro_load_game || !p_retro_run ||
        !p_retro_get_system_info || !p_retro_get_system_av_info || !p_retro_set_video_refresh) {
        finish("none", "core_init", 0, NULL);
        leave();
    }

    struct retro_system_info info;
    memset(&info, 0, sizeof info);
    p_retro_get_system_info(&info);
    p_retro_set_environment(environment);
    p_retro_set_video_refresh(video_refresh);
    if (p_retro_set_audio_sample) p_retro_set_audio_sample(audio_sample);
    if (p_retro_set_audio_sample_batch) p_retro_set_audio_sample_batch(audio_batch);
    if (p_retro_set_input_poll) p_retro_set_input_poll(input_poll);
    if (p_retro_set_input_state) p_retro_set_input_state(input_state);
    p_retro_init();

    stage("load");
    struct retro_game_info game;
    memset(&game, 0, sizeof game);
    game.path = game_path;
    void *buffer = NULL;
    if (!info.need_fullpath) {
        FILE *f = open_utf8(game_path);
        if (!f) { finish("none", "load", 0, info.library_version); leave(); }   /* the file could not be read */
        fseek(f, 0, SEEK_END);
        long size = ftell(f);
        fseek(f, 0, SEEK_SET);
        buffer = malloc(size > 0 ? (size_t)size : 1);
        if (!buffer || (size > 0 && fread(buffer, 1, (size_t)size, f) != (size_t)size)) {
            fclose(f);
            finish("none", "load", 0, info.library_version);
            leave();
        }
        fclose(f);
        game.data = buffer;
        game.size = (size_t)size;
    }
    if (!p_retro_load_game(&game)) { finish("fails", "load", 0, info.library_version); leave(); }

    struct retro_system_av_info av;
    memset(&av, 0, sizeof av);
    p_retro_get_system_av_info(&av);
    double fps = av.timing.fps > 1.0 && av.timing.fps < 1000.0 ? av.timing.fps : 60.0;
    const unsigned long total = (unsigned long)frames_wanted;
    for (int k = 0; k < SNAP_COUNT; ++k)                  /* 0-based: the 60th frame at 60 fps for 1 s */
        snap_at[k] = (unsigned long)(fps * snap_secs[k]) - 1;
    const unsigned long second = (unsigned long)fps;

    if (play_mode) {                                      /* run until the window is closed */
        play_open(play_title, av.geometry.aspect_ratio, av.timing.sample_rate);
        while (!pw_quit) {
            p_retro_run();
            play_pump();
            play_pace(fps);
        }
        play_close();
        leave();
    }

    stage("driver");
    for (frames_run = 0; frames_run < total; ++frames_run) {
        p_retro_run();
        if (frames_run == 0) stage("video");
        /* A picture that clearly moves needs no more frames: stop at the end of that second. */
        if (stop_changes && second && (frames_run + 1) % second == 0 && changes >= stop_changes) {
            ++frames_run;
            break;
        }
    }

    /* The final frame is not saved again when the last timed picture already is that frame. */
    if (snapshot_dir && last_frame && last_snap + 1 != (long)frames_run) {
        const unsigned bpp = pixel_format == RETRO_PIXEL_FORMAT_XRGB8888 ? 4 : 2;
        write_bmp("last", last_frame, last_w, last_h, (size_t)last_w * bpp);
    }
    /* The frames ran to the end. A core that loaded the game but said files are missing still refused it. */
    if (core_message[0]) finish("fails", "load", fps, info.library_version);
    else finish("ok", NULL, fps, info.library_version);
    leave();
}

#ifdef _WIN32
int wmain(int argc, wchar_t **wargv) {
    char **argv = (char **)malloc(sizeof(char *) * (size_t)(argc + 1));
    for (int i = 0; i < argc; ++i) argv[i] = narrow(wargv[i]);
    argv[argc] = NULL;
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);   /* no crash dialog box */
    return run(argc, argv);
}
#else
int main(int argc, char **argv) { return run(argc, argv); }
#endif
