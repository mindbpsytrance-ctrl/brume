// clouds/dsp/audio_buffer.h (Emilie Gillet, MIT): AudioBuffer<RESOLUTION_16_BIT> and
// AudioBuffer<RESOLUTION_8_BIT_MU_LAW>, two channels (the processor's buffer_16_[2] and
// buffer_8_[2]; only one resolution is live at a time). Channel c's samples live at
// c * ab_alloc in ab_s16 (16-bit) or ab_s8 (mu-law codes): ab_alloc samples each, of which the
// last kInterpolationTail = 8 mirror the first 8 (ab_size = ab_alloc - 8 is the ring).
// Largest layouts: 16-bit stereo 2 x 32704, 8-bit stereo 2 x 65408 (mono: 59392 / 118784).
// The crossfade tails (int16_t tail_buffer_[2][256]) are ab_tail[c * 256 + i].
//
// Divergence from upstream, only where upstream reads outside its buffer: a Hermite read
// whose 4 taps pass ab_alloc wraps around the ring instead (upstream reads whatever memory
// follows: the FX workspace or another object). The looper's first crossfade after a freeze
// can do this when the write head sits within ~60 samples of the ring's end.

    i16[65408] ab_s16;
    i8[130816] ab_s8;
    i16[512] ab_tail;
    bool ab_mu_law = false;
    i32 ab_alloc = 0;
    i32 ab_size = 0;
    i32[2] ab_head;
    i32[2] ab_xfade;

    // Init(buffer, size, tail) for channel c; size = samples (bytes >> 1 for 16-bit).
    void ab_init(i32 c, bool mu_law, i32 size)
    {
        ab_mu_law = mu_law;
        ab_alloc = size;
        ab_size = size - 8;
        ab_head[c] = 0;
        ab_xfade[c] = 0;
        i32 base = c * size;
        if (mu_law) { for (i32 i = 0; (i < size); ++i) ab_s8[base + i] = cast(127, i8); }
        else { for (i32 i = 0; (i < size); ++i) ab_s16[base + i] = cast(0, i16); }
    }

    // Write(float in)
    void ab_write(i32 c, f32 in)
    {
        i32 base = c * ab_alloc;
        i32 h = ab_head[c];
        i32 v = clip16(cast(in * 32768.0, i32));
        if (ab_mu_law)
        {
            ab_s8[base + h] = cast(lin2mulaw(v), i8);
            if (h < 8) ab_s8[base + h + ab_size] = ab_s8[base + h];
        }
        else
        {
            ab_s16[base + h] = cast(v, i16);
            if (h < 8) ab_s16[base + h + ab_size] = ab_s16[base + h];
        }
        h = h + 1;
        if (h >= ab_size) h = 0;
        ab_head[c] = h;
    }

    // WriteFade(in, size, stride, write): `in` is ab_in[0..size), filled by the caller.
    f32[32] ab_in;
    void ab_write_fade(i32 c, i32 size, bool write)
    {
        if (!write)
        {
            // Keep recording into the tail, to crossfade with when recording resumes.
            i32 n = 0;
            while (n < size && ab_xfade[c] < 256)
            {
                ab_tail[c * 256 + ab_xfade[c]] = cast(clip16(cast(ab_in[n] * 32767.0, i32)), i16);
                ab_xfade[c] = ab_xfade[c] + 1;
                n = n + 1;
            }
        }
        else if (ab_xfade[c] == 0 && !ab_mu_law && ab_head[c] >= 8 && ab_head[c] < (ab_size - size))
        {
            // Fast routine (note 32767, where Write() scales by 32768).
            i32 base = c * ab_alloc;
            for (i32 n = 0; (n < size); ++n)
            {
                ab_s16[base + ab_head[c]] = cast(clip16(cast(ab_in[n] * 32767.0, i32)), i16);
                ab_head[c] = ab_head[c] + 1;
            }
        }
        else
        {
            for (i32 n = 0; (n < size); ++n)
            {
                f32 sample = ab_in[n];
                if (ab_xfade[c] != 0)
                {
                    ab_xfade[c] = ab_xfade[c] - 1;
                    // upstream reads tail_[256] (past the tail) on the last step, with gain 0
                    i32 k = 256 - ab_xfade[c];
                    f32 tail_sample = k < 256 ? cast(ab_tail[c * 256 + k], f32) : 0.0;
                    f32 gain = cast(ab_xfade[c], f32) * 0.00390625;
                    sample = sample + (tail_sample / 32768.0 - sample) * gain;
                }
                ab_write(c, sample);
            }
        }
    }

    // One stored sample as a float (int16 value, or the mu-law code decoded to int16).
    f32 ab_tap(i32 c, i32 i_in)
    {
        i32 i = i_in;
        if (i >= ab_alloc) i = i - ab_size;   // see the divergence note above
        if (ab_mu_law) return cast(mulaw2lin(cast(ab_s8[c * ab_alloc + i], i32)), f32);
        return cast(ab_s16[c * ab_alloc + i], f32);
    }

    // ReadZOH / ReadLinear(integral, fractional)
    f32 ab_read_zoh(i32 c, i32 integral_in)
    {
        i32 integral = integral_in;
        if (integral >= ab_size) integral = integral - ab_size;
        return ab_tap(c, integral) * (1.0 / 32768.0);
    }
    f32 ab_read_linear(i32 c, i32 integral_in, i32 fractional)
    {
        i32 integral = integral_in;
        if (integral >= ab_size) integral = integral - ab_size;
        f32 t = cast(fractional, f32) / 65536.0;
        f32 x0 = ab_tap(c, integral);
        f32 x1 = ab_tap(c, integral + 1);
        return (x0 + (x1 - x0) * t) * (1.0 / 32768.0);
    }

    // ReadHermite(integral, fractional): fractional is the uint16 the caller passes.
    f32 ab_read_hermite(i32 c, i32 integral_in, i32 fractional)
    {
        i32 integral = integral_in;
        if (integral >= ab_size) integral = integral - ab_size;
        f32 t = cast(fractional, f32) / 65536.0;
        f32 xm1 = ab_tap(c, integral);
        f32 x0 = ab_tap(c, integral + 1);
        f32 x1 = ab_tap(c, integral + 2);
        f32 x2 = ab_tap(c, integral + 3);
        f32 scale = 1.0 / 32768.0;
        // Laurent de Soras's Hermite interpolator.
        f32 cc = (x1 - xm1) * 0.5;
        f32 v = x0 - x1;
        f32 w = cc + v;
        f32 a = w + v + (x2 - x0) * 0.5;
        f32 b_neg = w + a;
        return ((((a * t) - b_neg) * t + cc) * t + x0) * scale;
    }
