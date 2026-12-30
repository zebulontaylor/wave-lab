"""Emit the 10,000 launches in wave-array/tb/small_hd_tb.sv for the custom adapter."""


def words():
    seed = 0xD15A4CE5
    for i in range(10_000):
        seed = (1664525 * seed + 1013904223) & 0xFFFFFFFF
        a = seed >> 20
        b = a ^ i if i < 4096 else (seed >> 8) & 0xFFF
        result = sum((((a ^ b) >> (3 * lane)) & 7).bit_count() << (2 * lane)
                     for lane in range(4))
        yield (b << 12) | a, result


if __name__ == "__main__":
    print("launch a:12 b:12")
    print("capture result:8")
    for inputs, result in words():
        print(f"{inputs:06x} {result:02x}")
