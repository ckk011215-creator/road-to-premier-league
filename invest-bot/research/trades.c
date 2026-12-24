/* 第九十九輪：把一個月的逐宗場外沽空成交（FINRA 每月檔案，zip）由標準輸入讀入，邊解壓邊加總，不留下原始檔案。
   編譯：gcc -O2 -o trades trades.c -lz
   用法：curl -s 網址 | ./trades 代號檔案 輸出檔案        代號檔案每行一個代號，次序就是輸出的次序
   標準輸出：行數、用了的宗數、股數或價錢不合理的宗數、檔案自己寫的宗數。
   輸出：float32，31 日 × 代號 × 格。每格的次序是「股數、宗數」×「價錢 4 類」×「金額 4 類」×「時間 4 類」，最後一格是豁免沽空（E）的股數。
   價錢：0 是整數美仙，1 是美仙以下 0 至 0.4，2 是 0.4 至 0.6，3 是 0.6 至 1。金額：不足 2,000、2,000 至 20,000、20,000 至 200,000、200,000 美元或以上。
   時間：0 是 9:30 至 10:00，1 是 10:00 至 15:30，2 是 15:30 至 16:00，3 是正常交易時間以外。 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

#define CELLS 64
#define WIDE (2 * CELLS + 1)
#define SLOTS 65536
#define ROOM (1 << 22)

static char name[SLOTS][16]; static int slot[SLOTS]; static long lines, used, odd, said = -1;

static unsigned hash(const char *s, int n) { unsigned h = 2166136261u; for (int i = 0; i < n; i++) h = (h ^ (unsigned char)s[i]) * 16777619u; return h & (SLOTS - 1); }

static int find(const char *s, int n) {
    if (n < 1 || n > 15) return -1;
    for (unsigned h = hash(s, n); name[h][0]; h = (h + 1) & (SLOTS - 1)) if (!name[h][n] && !memcmp(name[h], s, n)) return slot[h];
    return -1;
}

static void row(const char *s, const char *end, float *out, int count) {
    const char *f[9]; int k = 0; f[k++] = s;
    for (const char *p = s; p < end && k < 9; p++) if (*p == '|') f[k++] = p + 1;
    lines++;
    if (k == 1 && end > s && *s >= '0' && *s <= '9') said = atol(s);                       /* 最後一行只有宗數，用來核對檔案是否完整 */
    if (k < 8) return;
    int i = find(f[1], (int)(f[2] - f[1] - 1)); if (i < 0) return;
    if (f[3] - f[2] != 9) return;                                                           /* 第一行是欄名 */
    int day = (f[2][6] - '0') * 10 + f[2][7] - '0'; if (day < 1 || day > 31) return;
    const char *p = f[3]; int h = 0, m = 0;
    while (*p >= '0' && *p <= '9') h = h * 10 + *p++ - '0';
    if (*p == ':') { p++; while (*p >= '0' && *p <= '9') m = m * 10 + *p++ - '0'; }
    int at = h * 60 + m, when = at < 570 || at >= 960 ? 3 : at < 600 ? 0 : at < 930 ? 1 : 2;
    double size = 0, unit = .1; for (p = f[5]; *p >= '0' && *p <= '9'; p++) size = size * 10 + *p - '0';
    if (*p == '.') for (p++; *p >= '0' && *p <= '9'; p++, unit *= .1) size += unit * (*p - '0');
    long whole = 0, rest = 0; int d = 0; for (p = f[6]; *p >= '0' && *p <= '9'; p++) whole = whole * 10 + *p - '0';
    if (*p == '.') for (p++; *p >= '0' && *p <= '9'; p++) if (d < 6) { rest = rest * 10 + *p - '0'; d++; }
    for (; d < 6; d++) rest *= 10;
    double price = whole + rest / 1e6; long z = rest % 10000;                               /* 美仙以下，單位是萬分之一美仙 */
    if (size <= 0 || price <= 0) { odd++; return; }
    int kind = z == 0 ? 0 : z < 4000 ? 1 : z <= 6000 ? 2 : 3; double usd = size * price; int big = usd < 2e3 ? 0 : usd < 2e4 ? 1 : usd < 2e5 ? 2 : 3;
    float *c = out + ((long)(day - 1) * count + i) * WIDE; int q = kind * 16 + big * 4 + when; c[q] += (float)size; c[CELLS + q] += 1; if (f[4][0] == 'E') c[2 * CELLS] += (float)size;
    used++;
}

static int need(unsigned char *b, int n) { return (int)fread(b, 1, n, stdin) == n; }

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    FILE *f = fopen(argv[1], "r"); char s[64]; int count = 0; if (!f) return 2;
    while (fgets(s, sizeof s, f)) { int n = (int)strcspn(s, "\r\n"); s[n] = 0; if (n > 0 && n < 16) { unsigned h = hash(s, n); while (name[h][0]) h = (h + 1) & (SLOTS - 1); memcpy(name[h], s, n + 1); slot[h] = count; } count++; }
    fclose(f); float *out = calloc((size_t)31 * count * WIDE, sizeof(float)); unsigned char head[30]; static unsigned char in[1 << 18]; static char buf[ROOM + 1]; if (!out) return 3;
    if (!need(head, 30) || memcmp(head, "PK\3\4", 4) || ((head[8] | head[9] << 8) != 8 && (head[8] | head[9] << 8) != 0)) { fprintf(stderr, "不是預期的 zip\n"); return 4; }
    int skip = (head[26] | head[27] << 8) + (head[28] | head[29] << 8); while (skip > 0) { int n = skip < (int)sizeof in ? skip : (int)sizeof in; if (!need(in, n)) return 4; skip -= n; }
    z_stream z; memset(&z, 0, sizeof z); inflateInit2(&z, -15); int r = Z_OK; size_t have = 0;
    if (!head[8]) {                                                                         /* 沒有成交的月份，檔案很細，沒有壓縮 */
        size_t n = head[18] | head[19] << 8 | head[20] << 16 | (size_t)head[21] << 24; if (n >= ROOM || !need((unsigned char *)buf, (int)n)) { fprintf(stderr, "檔案不完整\n"); return 5; }
        char *a = buf, *end = buf + n, *e; while ((e = memchr(a, '\n', end - a))) { row(a, e, out, count); a = e + 1; }
        have = end - a; memmove(buf, a, have); r = Z_STREAM_END;
    }
    while (r != Z_STREAM_END) {
        if (!z.avail_in) { z.avail_in = (unsigned)fread(in, 1, sizeof in, stdin); z.next_in = in; if (!z.avail_in) { fprintf(stderr, "檔案不完整\n"); return 5; } }
        z.next_out = (unsigned char *)buf + have; z.avail_out = (unsigned)(ROOM - have); r = inflate(&z, Z_NO_FLUSH); if (r != Z_OK && r != Z_STREAM_END && r != Z_BUF_ERROR) { fprintf(stderr, "解壓出錯 %d\n", r); return 5; }
        size_t n = ROOM - z.avail_out; if (n < ROOM && r != Z_STREAM_END) { have = n; continue; }
        char *a = buf, *end = buf + n, *e; while ((e = memchr(a, '\n', end - a))) { row(a, e, out, count); a = e + 1; }
        have = end - a; if (have == ROOM) { fprintf(stderr, "一行太長\n"); return 6; } memmove(buf, a, have);
    }
    if (have) { buf[have] = '\n'; row(buf, buf + have, out, count); }
    f = fopen(argv[2], "wb"); if (!f || fwrite(out, sizeof(float), (size_t)31 * count * WIDE, f) != (size_t)31 * count * WIDE) return 7;
    fclose(f); printf("%ld %ld %ld %ld\n", lines, used, odd, said); return 0;
}
