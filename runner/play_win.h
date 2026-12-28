/* SPDX-License-Identifier: GPL-3.0-or-later
 * Copyright (C) 2026 Equuleus Works
 *
 * Play mode of ponia-l3run: a plain window with the core's picture and its sound, so a person can
 * look at and listen to a run. No input is passed to the core. Esc or closing the window ends it.
 * Included by ponia_l3run.c after the pixel format and the wide-string helpers are defined.
 */
#ifdef _WIN32
#include <mmsystem.h>

#define PW_BUFS 12
#define PW_CHUNK 1024                      /* sample frames per sound buffer */

static HWND pw_hwnd;
static int pw_quit;
static uint32_t *pw_pix;                   /* the latest picture as top-down 32-bit BGRA */
static size_t pw_cap;
static unsigned pw_w, pw_h;
static double pw_aspect;
static HWAVEOUT pw_wo;
static WAVEHDR pw_hdr[PW_BUFS];
static int16_t *pw_snd[PW_BUFS];
static unsigned pw_cur, pw_fill;

static void pw_draw(HDC dc) {
    RECT rc;
    GetClientRect(pw_hwnd, &rc);
    int cw = rc.right - rc.left, ch = rc.bottom - rc.top;
    if (cw <= 0 || ch <= 0) return;
    PatBlt(dc, 0, 0, cw, ch, BLACKNESS);
    if (!pw_pix || !pw_w || !pw_h) return;
    double aspect = pw_aspect > 0.1 ? pw_aspect : (double)pw_w / (double)pw_h;
    int dw = cw, dh = (int)(cw / aspect);
    if (dh > ch) { dh = ch; dw = (int)(ch * aspect); }
    BITMAPINFO bi;
    memset(&bi, 0, sizeof bi);
    bi.bmiHeader.biSize = sizeof bi.bmiHeader;
    bi.bmiHeader.biWidth = (LONG)pw_w;
    bi.bmiHeader.biHeight = -(LONG)pw_h;
    bi.bmiHeader.biPlanes = 1;
    bi.bmiHeader.biBitCount = 32;
    bi.bmiHeader.biCompression = BI_RGB;
    SetStretchBltMode(dc, COLORONCOLOR);
    StretchDIBits(dc, (cw - dw) / 2, (ch - dh) / 2, dw, dh, 0, 0, (int)pw_w, (int)pw_h, pw_pix, &bi, DIB_RGB_COLORS, SRCCOPY);
}

static LRESULT CALLBACK pw_proc(HWND h, UINT m, WPARAM w, LPARAM l) {
    switch (m) {
    case WM_CLOSE: pw_quit = 1; return 0;
    case WM_KEYDOWN: if (w == VK_ESCAPE) pw_quit = 1; return 0;
    case WM_ERASEBKGND: return 1;
    case WM_PAINT: {
        PAINTSTRUCT ps;
        HDC dc = BeginPaint(h, &ps);
        pw_draw(dc);
        EndPaint(h, &ps);
        return 0;
    }
    default: return DefWindowProcW(h, m, w, l);
    }
}

static void play_pump(void) {
    MSG msg;
    while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
}

static void play_open(const char *title, double aspect, double sample_rate) {
    WNDCLASSW wc;
    memset(&wc, 0, sizeof wc);
    wc.lpfnWndProc = pw_proc;
    wc.hInstance = GetModuleHandleW(NULL);
    wc.hCursor = LoadCursorW(NULL, (LPCWSTR)IDC_ARROW);
    wc.lpszClassName = L"PoniaPlay";
    RegisterClassW(&wc);
    RECT r = {0, 0, 800, 600};
    AdjustWindowRect(&r, WS_OVERLAPPEDWINDOW, FALSE);
    wchar_t *wt = widen(title && title[0] ? title : "Ponia");
    pw_hwnd = CreateWindowExW(0, L"PoniaPlay", wt, WS_OVERLAPPEDWINDOW | WS_VISIBLE, CW_USEDEFAULT, CW_USEDEFAULT,
                              r.right - r.left, r.bottom - r.top, NULL, NULL, wc.hInstance, NULL);
    free(wt);
    pw_aspect = aspect;
    if (!pw_hwnd) pw_quit = 1;
    WAVEFORMATEX fmt;
    memset(&fmt, 0, sizeof fmt);
    fmt.wFormatTag = WAVE_FORMAT_PCM;
    fmt.nChannels = 2;
    fmt.nSamplesPerSec = (DWORD)(sample_rate > 8000.0 && sample_rate < 192000.0 ? sample_rate : 44100.0);
    fmt.wBitsPerSample = 16;
    fmt.nBlockAlign = 4;
    fmt.nAvgBytesPerSec = fmt.nSamplesPerSec * 4;
    if (waveOutOpen(&pw_wo, WAVE_MAPPER, &fmt, 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR) { pw_wo = NULL; return; }
    for (int i = 0; i < PW_BUFS; ++i) {
        pw_snd[i] = (int16_t *)calloc(PW_CHUNK * 2, sizeof(int16_t));
        pw_hdr[i].lpData = (LPSTR)pw_snd[i];
        pw_hdr[i].dwBufferLength = PW_CHUNK * 4;
        waveOutPrepareHeader(pw_wo, &pw_hdr[i], sizeof pw_hdr[i]);
    }
}

static void play_present(const void *data, unsigned width, unsigned height, size_t pitch) {
    if (!data || !width || !height) return;
    if ((size_t)width * height > pw_cap) {
        pw_cap = (size_t)width * height;
        free(pw_pix);
        pw_pix = (uint32_t *)malloc(pw_cap * sizeof(uint32_t));
        if (!pw_pix) { pw_cap = 0; return; }
    }
    pw_w = width;
    pw_h = height;
    for (unsigned y = 0; y < height; ++y) {
        const uint8_t *line = (const uint8_t *)data + (size_t)y * pitch;
        uint32_t *out = pw_pix + (size_t)y * width;
        for (unsigned x = 0; x < width; ++x) {
            if (pixel_format == RETRO_PIXEL_FORMAT_XRGB8888) {
                out[x] = ((const uint32_t *)line)[x];
            } else {
                uint16_t p = ((const uint16_t *)line)[x];
                unsigned r, g, b;
                if (pixel_format == RETRO_PIXEL_FORMAT_RGB565) {
                    r = (p >> 11) & 31; g = (p >> 5) & 63; b = p & 31;
                    r = (r << 3) | (r >> 2); g = (g << 2) | (g >> 4); b = (b << 3) | (b >> 2);
                } else {
                    r = (p >> 10) & 31; g = (p >> 5) & 31; b = p & 31;
                    r = (r << 3) | (r >> 2); g = (g << 3) | (g >> 2); b = (b << 3) | (b >> 2);
                }
                out[x] = (r << 16) | (g << 8) | b;
            }
        }
    }
    HDC dc = GetDC(pw_hwnd);
    if (dc) { pw_draw(dc); ReleaseDC(pw_hwnd, dc); }
}

static void play_audio(const int16_t *d, size_t frames) {
    if (!pw_wo) return;
    while (frames) {
        if (pw_hdr[pw_cur].dwFlags & WHDR_INQUEUE) return;          /* every buffer is still playing: drop */
        size_t n = PW_CHUNK - pw_fill;
        if (n > frames) n = frames;
        memcpy(pw_snd[pw_cur] + (size_t)pw_fill * 2, d, n * 4);
        pw_fill += (unsigned)n;
        d += n * 2;
        frames -= n;
        if (pw_fill == PW_CHUNK) {
            waveOutWrite(pw_wo, &pw_hdr[pw_cur], sizeof pw_hdr[pw_cur]);
            pw_cur = (pw_cur + 1) % PW_BUFS;
            pw_fill = 0;
        }
    }
}

/* Keeps the speed of the core's own clock: by the sound queue when there is sound, else by time. */
static void play_pace(double fps) {
    static LARGE_INTEGER next, freq;
    if (pw_wo) {
        for (;;) {
            int queued = 0;
            for (int i = 0; i < PW_BUFS; ++i) if (pw_hdr[i].dwFlags & WHDR_INQUEUE) ++queued;
            if (queued <= 3 || pw_quit) break;
            Sleep(1);
            play_pump();
        }
        return;
    }
    if (!freq.QuadPart) { QueryPerformanceFrequency(&freq); QueryPerformanceCounter(&next); }
    next.QuadPart += (LONGLONG)((double)freq.QuadPart / fps);
    for (;;) {
        LARGE_INTEGER now;
        QueryPerformanceCounter(&now);
        if (now.QuadPart >= next.QuadPart || pw_quit) break;
        Sleep(1);
        play_pump();
    }
}

static void play_close(void) {
    if (pw_wo) waveOutReset(pw_wo);
}
#else
static int pw_quit;
static void play_pump(void) {}
static void play_open(const char *title, double aspect, double sample_rate) { (void)title; (void)aspect; (void)sample_rate; pw_quit = 1; }
static void play_present(const void *data, unsigned width, unsigned height, size_t pitch) { (void)data; (void)width; (void)height; (void)pitch; }
static void play_audio(const int16_t *d, size_t frames) { (void)d; (void)frames; }
static void play_pace(double fps) { (void)fps; }
static void play_close(void) {}
#endif
