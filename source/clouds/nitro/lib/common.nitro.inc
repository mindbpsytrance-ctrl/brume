// Shared by the Clouds ports: stmlib helpers (Emilie Gillet, MIT).

    i32 clip16(i32 x)
    {
        if (x < -32768) return -32768;
        if (x > 32767) return 32767;
        return x;
    }
    f32 constrain(f32 v, f32 lo, f32 hi)
    {
        if (v < lo) return lo;
        if (v > hi) return hi;
        return v;
    }
    // stmlib/dsp/dsp.h
    f32 soft_limit(f32 x) { return x * (27.0 + x * x) / (27.0 + 9.0 * x * x); }
    i32 soft_convert(f32 x) { return clip16(cast(soft_limit(x * 0.5) * 32768.0, i32)); }

    // stmlib/utils/random.h: one LCG shared by everything (Random::rng_state_ = 0x21); call
    // rng_init() once from the runtime-magic block.
    u32 rng_state = 0;
    void rng_init() { rng_state = cast(33, u32); }
    u32 rng_word()
    {
        rng_state = rng_state * cast(1664525, u32) + cast(1013904223, u32);
        return rng_state;
    }
    f32 rng_float() { return cast(rng_word(), f32) / 4294967296.0; }

    // stmlib/dsp/rsqrt.h
    f32 fast_rsqrt_carmack(f32 x)
    {
        u32 i = bitcast(x, u32);
        i = cast(1597463007, u32) - ((i >> 1) & cast(2147483647, u32));
        f32 y = bitcast(i, f32);
        f32 x2 = x * 0.5;
        return y * (1.5 - (x2 * y * y));
    }
