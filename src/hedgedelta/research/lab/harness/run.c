/* Reads the days one by one and asks the predictor. The days after today are not in memory yet. */
#include <stdint.h>
#include <time.h>

double lab_predict(const Data *d);

static void lab_read(void *to, size_t size, FILE *f) { if (size && fread(to, size, 1, f) != 1) { fprintf(stderr, "The file with the days ends too early\n"); exit(3); } }

int main(int argc, char **argv) {
    if (argc < 4) return 2;
    FILE *f = fopen(argv[1], "rb"), *out = fopen(argv[2], "wb");
    if (!f || !out) { fprintf(stderr, "A file cannot be opened\n"); return 3; }
    setvbuf(f, NULL, _IOFBF, 1 << 20);
    int32_t head[5]; lab_read(head, sizeof head, f);
    int shares = head[1], days = head[2], many = head[3], longest = head[4];
    if (many != LAB_FIELDS) { fprintf(stderr, "The data does not fit the program\n"); return 3; }
    Data *all = (Data *)calloc(shares, sizeof(Data));
    double **cols = (double **)calloc((size_t)shares * (many + 1), sizeof(double *));
    char (*names)[32] = (char (*)[32])calloc(shares, 32);
    int *asked = (int *)calloc(shares, sizeof(int)); size_t line = 8 + sizeof(double) * many; char *block = (char *)malloc(line * shares + 1);
    if (!all || !cols || !names || !asked || !block) { fprintf(stderr, "Not enough memory\n"); return 3; }
    for (int s = 0; s < shares; s++) {
        lab_read(names[s], 32, f);
        for (int c = 0; c <= many; c++) {
            double *a = cols[(size_t)s * (many + 1) + c] = (double *)malloc(sizeof(double) * longest);
            if (!a) { fprintf(stderr, "Not enough memory\n"); return 3; }
            for (int i = 0; i < longest; i++) a[i] = NAN;
        }
        lab_bind(&all[s], &cols[(size_t)s * (many + 1)]);
        all[s].share = s; all[s].ticker = names[s]; all[s].ahead = atoi(argv[3]);
    }
    clock_t told = clock();
    for (int k = 0; k < days; k++) {
        int32_t day[3]; lab_read(day, sizeof day, f); int n = 0;
        lab_read(block, line * day[2], f);
        for (int i = 0; i < day[2]; i++) {
            const char *b = block + line * i; int32_t who[2]; memcpy(who, b, sizeof who);
            Data *d = &all[who[0]]; double **a = &cols[(size_t)who[0] * (many + 1)];
            a[0][d->n] = day[0]; for (int c = 0; c < many; c++) memcpy(&a[c + 1][d->n], b + 8 + 8 * c, 8);
            d->n++; d->today = day[0];
            if (who[1]) asked[n++] = who[0];
        }
        for (int i = 0; i < n; i++) { double y = lab_predict(&all[asked[i]]); fwrite(&y, sizeof y, 1, out); }
        if (clock() - told > CLOCKS_PER_SEC / 2) { told = clock(); fprintf(stderr, "\x01%d %d\n", k + 1, days); fflush(stderr); }
    }
    fclose(out);
    return 0;
}
