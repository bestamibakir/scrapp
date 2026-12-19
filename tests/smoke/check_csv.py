"""Kullanım: check_csv.py GLOB MIN_ROWS [CONTAINS]. Veri satırı sayısı >= MIN_ROWS (ve varsa bir hücre CONTAINS içeriyorsa) 0, aksi 1."""
import csv
import glob
import sys


def main(argv):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Windows pipes default to cp1252; "satır" would crash
    pattern, minimum = argv[1], int(argv[2])
    needle = argv[3] if len(argv) > 3 else None
    rows, found = 0, needle is None
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f, delimiter=";")
            next(reader, None)
            for row in (r for r in reader if any(r)):  # blank rows (e.g. a stray \r) are not data
                rows += 1
                found = found or any(needle in cell for cell in row)
    ok = rows >= minimum and found
    print(f"{'TAMAM' if ok else 'BAŞARISIZ'}: {rows} satır (en az {minimum})"
          + (f", '{needle}' {'bulundu' if found else 'bulunamadı'}" if needle else ""))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
