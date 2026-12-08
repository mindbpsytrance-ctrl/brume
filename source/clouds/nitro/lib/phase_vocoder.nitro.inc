// clouds/dsp/pvoc/{phase_vocoder,stft,frame_transformation}.{h,cc}, stmlib/fft/shy_fft.h
// (ShyFFT<float, 4096, RotationPhasor>) and stmlib/dsp/atan.h (fast_atan2r) (Emilie Gillet,
// MIT): the spectral mode (PLAYBACK_MODE_SPECTRAL). A 4096-point STFT, hop 1024, per channel;
// magnitudes stored into "textures" (POSITION picks), warped (SIZE), pitch-shifted, quantized
// (TEXTURE), random phases and refresh (DENSITY), glitches while the gate is high.
//
// Memory, as the module shares it:
//   pv_fft[0..4096) is fft_in_ = ifft_in_, pv_fft[4096..8192) is fft_out_ = ifft_out_, one pair
//   for both channels. ShyFFT uses its fin as scratch: kept, since one stale value is read
//   (ShiftMagnitudes up leaves temp[0] = ifft_in[2032] unwritten; a max_element then sees it).
//   SetPhases writes uint32 phases over ifft_in's imaginary half and PolarToRectangular reads
//   them back: every one of those slots is rewritten as a float before any float read, so the
//   phases live in pv_syn_phase instead.
//   The phases (uint16) live in the last texture's memory upstream (phases_, phases_delta_):
//   pv_phase / pv_phase_delta here, zeroed at Init. Divergence: after a switch into spectral
//   mode upstream finds there whatever the audio buffer held (zero from a cold start).

    // ---------------------------------------------------------------- ShyFFT<float, 4096>
    f32[8192] pv_fft;
    i32[256] fft_bit_rev;
    f32[18] fft_sin_cos;
    i32[18] fft_bits;
    f32 fft_cos = 0.0;
    f32 fft_sin = 0.0;
    f32 fft_real = 0.0;
    f32 fft_imag = 0.0;

    void fft_init()
    {
        // bit_rev_256_lut_: the byte reversal
        for (i32 i = 0; (i < 256); ++i)
        {
            i32 r = 0;
            for (i32 b = 0; (b < 8); ++b)
            {
                if (((i >> b) & 1) != 0) r = r | (128 >> b);
            }
            fft_bit_rev[i] = r;
        }
        // RotationPhasor::Init: cosf / sinf (glibc) of pi / 2^pass, pass 3..11, as bits
        fft_bits = [1064076126, 1053028118, 1065030846, 1044891074, 1065272429, 1036565814,
                    1065333007, 1028193072, 1065348163, 1019808432, 1065351953, 1011420816,
                    1065352900, 1003032456, 1065353137, 994643910, 1065353196, 986255318];
        for (i32 i = 0; (i < 18); ++i) fft_sin_cos[i] = bitcast(cast(fft_bits[i], u32), f32);
    }

    f32 fft_sqrt_2_div_2() { return bitcast(cast(1060439283, u32), f32); }

    void fft_start(i32 pass)
    {
        i32 index = (pass - 3) << 1;
        fft_cos = fft_sin_cos[index];
        fft_real = fft_cos;
        fft_sin = fft_sin_cos[index + 1];
        fft_imag = fft_sin;
    }

    void fft_rotate()
    {
        f32 temp = fft_cos * fft_real - fft_sin * fft_imag;
        fft_sin = fft_cos * fft_imag + fft_sin * fft_real;
        fft_cos = temp;
    }

    i32 fft_rev(i32 i) { return ((fft_bit_rev[i & 255] << 8) | fft_bit_rev[i >> 8]) >> 4; }

    // DirectTransform<float, 12>: fin pv_fft[0..), fout pv_fft[4096..) (fin lost)
    void fft_direct()
    {
        i32 fin = 0;
        i32 fout = 4096;
        i32 d = fout;
        {
            i32 i = 0;
            while (i < 4096)
            {
                i32 r0 = fft_rev(i);
                i32 r1 = r0 + 2048;
                i32 r2 = r0 + 1024;
                i32 r3 = r0 + 3072;
                pv_fft[d + 1] = pv_fft[fin + r0] - pv_fft[fin + r1];
                pv_fft[d + 3] = pv_fft[fin + r2] - pv_fft[fin + r3];
                f32 a = pv_fft[fin + r0] + pv_fft[fin + r1];
                f32 b = pv_fft[fin + r2] + pv_fft[fin + r3];
                pv_fft[d] = a + b;
                pv_fft[d + 2] = a - b;
                d = d + 4;
                i = i + 4;
            }
        }
        i32 s = fout;
        d = fin;
        f32 k = fft_sqrt_2_div_2();
        {
            i32 i = 0;
            while (i < 4096)
            {
                pv_fft[d + i] = pv_fft[s + i] + pv_fft[s + i + 4];
                pv_fft[d + i + 4] = pv_fft[s + i] - pv_fft[s + i + 4];
                pv_fft[d + i + 2] = pv_fft[s + i + 2];
                pv_fft[d + i + 6] = pv_fft[s + i + 6];
                f32 v = (pv_fft[s + i + 5] - pv_fft[s + i + 7]) * k;
                pv_fft[d + i + 1] = pv_fft[s + i + 1] + v;
                pv_fft[d + i + 3] = pv_fft[s + i + 1] - v;
                v = (pv_fft[s + i + 5] + pv_fft[s + i + 7]) * k;
                pv_fft[d + i + 5] = v + pv_fft[s + i + 3];
                pv_fft[d + i + 7] = v - pv_fft[s + i + 3];
                i = i + 8;
            }
        }
        for (i32 pass = 3; (pass < 12); ++pass)
        {
            i32 tmp = s;
            s = d;
            d = tmp;
            i32 n = 1 << pass;
            i32 n_2 = n >> 1;
            {
                i32 i = 0;
                while (i < 4096)
                {
                    i32 s1r = s + i;
                    i32 s2r = s1r + n;
                    i32 dr = d + i;
                    i32 di = dr + n;
                    pv_fft[dr] = pv_fft[s1r] + pv_fft[s2r];
                    pv_fft[di] = pv_fft[s1r] - pv_fft[s2r];
                    pv_fft[dr + n_2] = pv_fft[s1r + n_2];
                    pv_fft[di + n_2] = pv_fft[s2r + n_2];
                    i32 s1i = s1r + n_2;
                    i32 s2i = s1i + n;
                    fft_start(pass);
                    for (i32 j = 1; (j < n_2); ++j)
                    {
                        f32 c = fft_cos;
                        f32 sn = fft_sin;
                        f32 v = pv_fft[s2r + j] * c - pv_fft[s2i + j] * sn;
                        pv_fft[dr + j] = pv_fft[s1r + j] + v;
                        pv_fft[di - j] = pv_fft[s1r + j] - v;
                        v = pv_fft[s2r + j] * sn + pv_fft[s2i + j] * c;
                        pv_fft[di + j] = v + pv_fft[s1i + j];
                        pv_fft[di + n - j] = v - pv_fft[s1i + j];
                        fft_rotate();
                    }
                    i = i + (n << 1);
                }
            }
        }
        if (d != fout)
        {
            for (i32 i = 0; (i < 4096); ++i) pv_fft[fout + i] = pv_fft[d + i];
        }
    }

    // InverseTransform<float, 12>: fin pv_fft[0..), fout pv_fft[4096..) (fin lost)
    void fft_inverse()
    {
        i32 fin = 0;
        i32 fout = 4096;
        i32 s = fin;
        i32 d = fout;
        {
            i32 pass = 11;
            while (pass >= 3)
            {
                i32 n = 1 << pass;
                i32 n_2 = n >> 1;
                i32 i = 0;
                while (i < 4096)
                {
                    i32 sr = s + i;
                    i32 si = sr + n;
                    i32 d1r = d + i;
                    i32 d2r = d1r + n;
                    pv_fft[d1r] = pv_fft[sr] + pv_fft[si];
                    pv_fft[d2r] = pv_fft[sr] - pv_fft[si];
                    pv_fft[d1r + n_2] = pv_fft[sr + n_2] * 2.0;
                    pv_fft[d2r + n_2] = pv_fft[si + n_2] * 2.0;
                    i32 d1i = d1r + n_2;
                    i32 d2i = d1i + n;
                    fft_start(pass);
                    for (i32 j = 1; (j < n_2); ++j)
                    {
                        pv_fft[d1r + j] = pv_fft[sr + j] + pv_fft[si - j];
                        pv_fft[d1i + j] = pv_fft[si + j] - pv_fft[si + n - j];
                        f32 c = fft_cos;
                        f32 sn = fft_sin;
                        f32 vr = pv_fft[sr + j] - pv_fft[si - j];
                        f32 vi = pv_fft[si + j] + pv_fft[si + n - j];
                        pv_fft[d2r + j] = vr * c + vi * sn;
                        pv_fft[d2i + j] = vi * c - vr * sn;
                        fft_rotate();
                    }
                    i = i + (n << 1);
                }
                if (d == fout)
                {
                    s = fout;
                    d = fin;
                }
                else
                {
                    s = fin;
                    d = fout;
                }
                pass = pass - 1;
            }
        }
        if (d == fout)
        {
            for (i32 i = 0; (i < 4096); ++i) pv_fft[fout + i] = pv_fft[s + i];
        }
        s = fout;
        d = fin;
        f32 k = fft_sqrt_2_div_2();
        {
            i32 i = 0;
            while (i < 4096)
            {
                pv_fft[d + i] = pv_fft[s + i] + pv_fft[s + i + 4];
                pv_fft[d + i + 4] = pv_fft[s + i] - pv_fft[s + i + 4];
                pv_fft[d + i + 2] = pv_fft[s + i + 2] * 2.0;
                pv_fft[d + i + 6] = pv_fft[s + i + 6] * 2.0;
                pv_fft[d + i + 1] = pv_fft[s + i + 1] + pv_fft[s + i + 3];
                pv_fft[d + i + 3] = pv_fft[s + i + 5] - pv_fft[s + i + 7];
                f32 vr = pv_fft[s + i + 1] - pv_fft[s + i + 3];
                f32 vi = pv_fft[s + i + 5] + pv_fft[s + i + 7];
                pv_fft[d + i + 5] = (vr + vi) * k;
                pv_fft[d + i + 7] = (vi - vr) * k;
                i = i + 8;
            }
        }
        s = fin;
        d = fout;
        {
            i32 i = 0;
            while (i < 4096)
            {
                i32 r0 = fft_rev(i);
                i32 r1 = r0 + 2048;
                i32 r2 = r0 + 1024;
                i32 r3 = r0 + 3072;
                f32 b_0 = pv_fft[s] + pv_fft[s + 2];
                f32 b_2 = pv_fft[s] - pv_fft[s + 2];
                f32 b_1 = pv_fft[s + 1] * 2.0;
                f32 b_3 = pv_fft[s + 3] * 2.0;
                pv_fft[d + r0] = b_0 + b_1;
                pv_fft[d + r1] = b_0 - b_1;
                pv_fft[d + r2] = b_2 + b_3;
                pv_fft[d + r3] = b_2 - b_3;
                s = s + 4;
                i = i + 4;
            }
        }
    }

    // ---------------------------------------------------------------- stmlib helpers
    // Random::GetSample(): int16(GetWord() >> 16)
    i32 rng_sample()
    {
        i32 s = cast(rng_word() >>> cast(16, u32), i32);
        return s >= 32768 ? s - 65536 : s;
    }

    // fast_atan2r(y, x, &r): the angle (uint16, a full turn = 65536); the magnitude in pv_r
    f32 pv_r = 0.0;
    i32 fast_atan2r(f32 y_in, f32 x_in)
    {
        f32 squared_magnitude = x_in * x_in + y_in * y_in;
        if (squared_magnitude == 0.0)
        {
            pv_r = 0.0;
            return 0;
        }
        f32 rinv = fast_rsqrt_carmack(squared_magnitude);
        pv_r = rinv * squared_magnitude;
        bool x_negative = (bitcast(x_in, u32) >>> cast(31, u32)) != cast(0, u32);
        bool y_negative = (bitcast(y_in, u32) >>> cast(31, u32)) != cast(0, u32);
        i32 quadrant = (!x_negative && y_negative ? 4 : 0) | (x_negative ? 2 : 0);
        f32 x = fabs(x_in);
        f32 y = fabs(y_in);
        i32 angle = 0;
        if (y > x) angle = 16384 - atan_lut[cast(x * rinv * 512.0 + 0.5, i32)];
        else angle = atan_lut[cast(y * rinv * 512.0 + 0.5, i32)];
        if (x_negative != y_negative) angle = -angle;
        return (angle + (quadrant << 14)) & 65535;
    }

    // ---------------------------------------------------------------- FrameTransformation
    // (per channel c; size_ = 2032 bins, fft_size_ = 4096)
    f32[12192] pv_textures;      // channel c's texture t at (c * pv_num_textures + t) * 2032
    i32[4064] pv_phase;          // uint16 values, c * 2032 + i
    i32[4064] pv_phase_delta;
    u32[2032] pv_syn_phase;
    i32 pv_num_textures = 2;     // num_textures_ (one less than allocated: the last holds phases)
    i32[2] pv_glitch_algorithm;
    // the spectral parameters (GranularProcessor::ProcessGranular derives them)
    f32 pv_quantization = 0.0;
    f32 pv_refresh_rate = 0.0;
    f32 pv_warp = 0.0;
    f32 pv_phase_randomization = 0.0;

    i32 pv_texture(i32 c, i32 t) { return (c * pv_num_textures + t) * 2032; }

    void ft_init(i32 c)
    {
        pv_glitch_algorithm[c] = 0;
        for (i32 i = 0; (i < 2032); ++i)
        {
            pv_phase[c * 2032 + i] = 0;
            pv_phase_delta[c * 2032 + i] = 0;
        }
        for (i32 t = 0; (t < pv_num_textures); ++t)
        {
            i32 base = pv_texture(c, t);
            for (i32 i = 0; (i < 2032); ++i) pv_textures[base + i] = 0.0;
        }
    }

    // fft_data = pv_fft[4096..): real at +0, imaginary at +2048; magnitudes over the reals
    void ft_rectangular_to_polar(i32 c)
    {
        for (i32 i = 1; (i < 2032); ++i)
        {
            i32 angle = fast_atan2r(pv_fft[4096 + 2048 + i], pv_fft[4096 + i]);
            pv_fft[4096 + i] = pv_r;
            pv_phase_delta[c * 2032 + i] = (angle - pv_phase[c * 2032 + i]) & 65535;
            pv_phase[c * 2032 + i] = angle;
        }
    }

    void ft_set_phases(i32 c, f32 phase_randomization, f32 pitch_ratio)
    {
        for (i32 i = 0; (i < 2032); ++i)
        {
            pv_syn_phase[i] = cast(pv_phase[c * 2032 + i], u32);
            i32 advance = cast(cast(pv_phase_delta[c * 2032 + i], f32) * pitch_ratio, i32);
            pv_phase[c * 2032 + i] = (pv_phase[c * 2032 + i] + advance) & 65535;
        }
        f32 r = phase_randomization;
        r = (r - 0.05) * 1.06;
        r = constrain(r, 0.0, 1.0);
        r = r * r;
        i32 amount = cast(r * 32768.0, i32);
        for (i32 i = 0; (i < 2032); ++i)
        {
            pv_syn_phase[i] = pv_syn_phase[i] + cast((rng_sample() * amount) >> 14, u32);
        }
    }

    // fft_data = pv_fft[0..) (ifft_in)
    void ft_polar_to_rectangular()
    {
        for (i32 i = 1; (i < 2032); ++i)
        {
            i32 angle = cast(pv_syn_phase[i] & cast(65535, u32), i32) >> 6;
            f32 magnitude = pv_fft[i];
            pv_fft[i] = magnitude * lut_sin[angle + 256];
            pv_fft[2048 + i] = magnitude * lut_sin[angle];
        }
        for (i32 i = 2032; (i < 2048); ++i)
        {
            pv_fft[i] = 0.0;
            pv_fft[2048 + i] = 0.0;
        }
    }

    // std::max_element over x[0..2032) of pv_fft at `base`: the first largest
    i32 pv_max_index(i32 base)
    {
        i32 best = 0;
        for (i32 i = 1; (i < 2032); ++i)
        {
            if (pv_fft[base + best] < pv_fft[base + i]) best = i;
        }
        return best;
    }

    void ft_add_glitch(i32 c)
    {
        i32 algorithm = pv_glitch_algorithm[c];
        if (algorithm == 0)
        {
            // spectral hold and blow
            f32 held = 0.0;
            for (i32 i = 0; (i < 2032); ++i)
            {
                if ((rng_sample() & 15) == 0) held = pv_fft[i];
                pv_fft[i] = held;
                held = held * 1.01;
            }
        }
        else if (algorithm == 1)
        {
            // spectral shift up with aliasing
            f32 factor = 1.0 + cast(rng_sample() & 7, f32) / 4.0;
            f32 source = 0.0;
            for (i32 i = 0; (i < 2032); ++i)
            {
                source = source + factor;
                if (source >= 2032.0) source = 0.0;
                pv_fft[i] = pv_fft[cast(source, i32)];
            }
        }
        else if (algorithm == 2)
        {
            // kill the largest harmonic, boost the second largest
            pv_fft[pv_max_index(0)] = 0.0;
            i32 m = pv_max_index(0);
            pv_fft[m] = pv_fft[m] * 8.0;
        }
        else
        {
            // nasty high-pass
            for (i32 i = 0; (i < 2032); ++i)
            {
                if ((rng_sample() & 15) == 0) pv_fft[i] = pv_fft[i] * (cast(i, f32) / 16.0);
            }
        }
    }

    void ft_quantize_magnitudes(f32 amount_in)
    {
        f32 amount = amount_in;
        if (amount <= 0.48)
        {
            amount = amount * 2.0;
            f32 scale_down = 0.5 * semitones_to_ratio(-108.0 * (1.0 - amount * amount)) / 4096.0;
            f32 scale_up = 1.0 / scale_down;
            for (i32 i = 0; (i < 2032); ++i)
            {
                pv_fft[i] = scale_up * cast(cast(scale_down * pv_fft[i], i32), f32);
            }
        }
        else if (amount >= 0.52)
        {
            amount = (amount - 0.52) * 2.0;
            f32 norm = pv_fft[pv_max_index(0)];
            f32 inv_norm = 1.0 / (norm + 0.0001);
            for (i32 i = 1; (i < 2032); ++i)
            {
                f32 x = pv_fft[i] * inv_norm;
                f32 warped = 4.0 * x * (1.0 - x) * (1.0 - x) * (1.0 - x);
                pv_fft[i] = (x + (warped - x) * amount) * norm;
            }
        }
    }

    f32[24] kWarpPolynomials;

    // source = ifft_in (pv_fft[0..)), into temp = fft_out (pv_fft[4096..))
    void ft_warp_magnitudes(f32 amount_in)
    {
        f32 bin_width = 1.0 / 2032.0;
        f32 f = 0.0;
        f32 amount = amount_in * 4.0;
        i32 amount_integral = cast(amount, i32);
        f32 amount_fractional = amount - cast(amount_integral, f32);
        f32 a = kWarpPolynomials[amount_integral * 4] + (kWarpPolynomials[amount_integral * 4 + 4] - kWarpPolynomials[amount_integral * 4]) * amount_fractional;
        f32 b = kWarpPolynomials[amount_integral * 4 + 1] + (kWarpPolynomials[amount_integral * 4 + 5] - kWarpPolynomials[amount_integral * 4 + 1]) * amount_fractional;
        f32 cc = kWarpPolynomials[amount_integral * 4 + 2] + (kWarpPolynomials[amount_integral * 4 + 6] - kWarpPolynomials[amount_integral * 4 + 2]) * amount_fractional;
        f32 d = kWarpPolynomials[amount_integral * 4 + 3] + (kWarpPolynomials[amount_integral * 4 + 7] - kWarpPolynomials[amount_integral * 4 + 3]) * amount_fractional;
        for (i32 i = 1; (i < 2032); ++i)
        {
            f = f + bin_width;
            f32 wf = (d + f * (cc + f * (b + a * f))) * 2032.0;
            i32 wi = cast(wf, i32);
            f32 wfrac = wf - cast(wi, f32);
            f32 x0 = pv_fft[wi];
            f32 x1 = pv_fft[wi + 1];
            pv_fft[4096 + i] = x0 + (x1 - x0) * wfrac;
        }
    }

    // source = temp (pv_fft[4096..)), xf_polar = ifft_in: temp area pv_fft[2032..4064)
    void ft_shift_magnitudes(f32 pitch_ratio)
    {
        if (pitch_ratio == 1.0)
        {
            for (i32 i = 0; (i < 2032); ++i) pv_fft[2032 + i] = pv_fft[4096 + i];
        }
        else if (pitch_ratio > 1.0)
        {
            f32 index = 1.0;
            f32 increment = 1.0 / pitch_ratio;
            for (i32 i = 1; (i < 2032); ++i)
            {
                i32 k = cast(index, i32);
                f32 frac = index - cast(k, f32);
                f32 x0 = pv_fft[4096 + k];
                f32 x1 = pv_fft[4096 + k + 1];
                pv_fft[2032 + i] = x0 + (x1 - x0) * frac;
                index = index + increment;
            }
        }
        else
        {
            for (i32 i = 0; (i < 2032); ++i) pv_fft[2032 + i] = 0.0;
            f32 index = 1.0;
            f32 increment = pitch_ratio;
            for (i32 i = 1; (i < 2032); ++i)
            {
                i32 k = cast(index, i32);
                f32 frac = index - cast(k, f32);
                pv_fft[2032 + k] = pv_fft[2032 + k] + (1.0 - frac) * pv_fft[4096 + i];
                pv_fft[2032 + k + 1] = pv_fft[2032 + k + 1] + frac * pv_fft[4096 + i];
                index = index + increment;
            }
        }
        for (i32 i = 0; (i < 2032); ++i) pv_fft[i] = pv_fft[2032 + i];
    }

    // xf_polar = fft_out (pv_fft[4096..))
    void ft_store_magnitudes(i32 c, f32 position, f32 feedback_in)
    {
        f32 index_float = position * cast(pv_num_textures - 1, f32);
        i32 index_int = cast(index_float, i32);
        f32 index_fractional = index_float - cast(index_int, f32);
        f32 gain_a = 1.0 - index_fractional;
        f32 gain_b = index_fractional;
        i32 a = pv_texture(c, index_int);
        i32 b = pv_texture(c, index_int + (position == 1.0 ? 0 : 1));
        f32 feedback = feedback_in;
        if (feedback >= 0.5)
        {
            feedback = 2.0 * (feedback - 0.5);
            if (feedback < 0.5)
            {
                gain_a = gain_a * (1.0 - feedback);
                gain_b = gain_b * (1.0 - feedback);
                for (i32 i = 0; (i < 2032); ++i)
                {
                    f32 x = pv_fft[4096 + i];
                    pv_textures[a + i] = pv_textures[a + i] + (x - pv_textures[a + i]) * gain_a;
                    pv_textures[b + i] = pv_textures[b + i] + (x - pv_textures[b + i]) * gain_b;
                }
            }
            else
            {
                f32 t = (feedback - 0.5) * 0.7 + 0.5;
                f32 gain_new = t - 0.5;
                gain_new = gain_new * gain_new * 2.0 + 0.5;
                f32 gain_new_a = gain_a * gain_new;
                f32 gain_new_b = gain_b * gain_new;
                f32 gain_old_a = 1.0 - gain_a * (1.0 - t);
                f32 gain_old_b = 1.0 - gain_b * (1.0 - t);
                for (i32 i = 0; (i < 2032); ++i)
                {
                    f32 x = pv_fft[4096 + i];
                    pv_textures[a + i] = pv_textures[a + i] * gain_old_a + x * gain_new_a;
                    pv_textures[b + i] = pv_textures[b + i] * gain_old_b + x * gain_new_b;
                }
            }
        }
        else
        {
            feedback = feedback * 2.0;
            feedback = feedback * feedback;
            i32 threshold = cast(feedback * 65535.0, i32);
            for (i32 i = 0; (i < 2032); ++i)
            {
                f32 x = pv_fft[4096 + i];
                f32 gain = (rng_sample() & 65535) <= threshold ? 1.0 : 0.0;
                pv_textures[a + i] = pv_textures[a + i] + (x - pv_textures[a + i]) * (gain_a * gain);
                pv_textures[b + i] = pv_textures[b + i] + (x - pv_textures[b + i]) * (gain_b * gain);
            }
        }
    }

    // into xf_polar = ifft_in (pv_fft[0..))
    void ft_replay_magnitudes(i32 c, f32 position)
    {
        f32 index_float = position * cast(pv_num_textures - 1, f32);
        i32 index_int = cast(index_float, i32);
        f32 index_fractional = index_float - cast(index_int, f32);
        i32 a = pv_texture(c, index_int);
        i32 b = pv_texture(c, index_int + (position == 1.0 ? 0 : 1));
        for (i32 i = 0; (i < 2032); ++i)
        {
            pv_fft[i] = pv_textures[a + i] + (pv_textures[b + i] - pv_textures[a + i]) * index_fractional;
        }
    }

    // Process(parameters, fft_out = pv_fft[4096..), ifft_in = pv_fft[0..))
    void ft_process(i32 c, bool freeze, bool glitch, f32 position, f32 pitch)
    {
        pv_fft[4096] = 0.0;
        pv_fft[4096 + 2048] = 0.0;
        f32 pitch_ratio = semitones_to_ratio(pitch);
        if (!freeze)
        {
            ft_rectangular_to_polar(c);
            ft_store_magnitudes(c, position, pv_refresh_rate);
        }
        ft_replay_magnitudes(c, position);
        ft_warp_magnitudes(pv_warp);
        ft_shift_magnitudes(pitch_ratio);
        if (glitch) ft_add_glitch(c);
        ft_quantize_magnitudes(pv_quantization);
        ft_set_phases(c, pv_phase_randomization, pitch_ratio);
        ft_polar_to_rectangular();
        if (!glitch) pv_glitch_algorithm[c] = rng_sample() & 3;
        pv_fft[0] = 0.0;
        pv_fft[2048] = 0.0;
    }

    // ---------------------------------------------------------------- STFT (per channel)
    // analysis_ / synthesis_: buffer_size_ = 4096 + 1024 int16 each, channel c at c * 5120
    i16[10240] pv_analysis;
    i16[10240] pv_synthesis;
    i32[2] st_buffer_ptr;
    i32[2] st_process_ptr;
    i32[2] st_block_size;
    i32[2] st_ready;
    i32[2] st_done;
    i32 pv_num_channels = 2;

    void st_reset(i32 c)
    {
        st_buffer_ptr[c] = 0;
        st_process_ptr[c] = 2048;      // (2 * hop_size_) % buffer_size_
        st_block_size[c] = 0;
        for (i32 i = 0; (i < 5120); ++i)
        {
            pv_analysis[c * 5120 + i] = cast(0, i16);
            pv_synthesis[c * 5120 + i] = cast(0, i16);
        }
        st_ready[c] = 0;
        st_done[c] = 0;
    }

    // Process: `size` frames of channel c from pv_in into pv_out
    f32[64] pv_in;
    f32[64] pv_out;

    void st_process(i32 c, i32 size_in)
    {
        i32 size = size_in;
        i32 at = 0;
        while (size > 0)
        {
            i32 processed = 1024 - st_block_size[c];
            if (size < processed) processed = size;
            for (i32 i = 0; (i < processed); ++i)
            {
                i32 sample = cast(pv_in[at + i] * 32768.0, i32);
                pv_analysis[c * 5120 + st_buffer_ptr[c] + i] = cast(clip16(sample), i16);
                pv_out[at + i] = cast(pv_synthesis[c * 5120 + st_buffer_ptr[c] + i], f32) / 16384.0;
            }
            at = at + processed;
            st_block_size[c] = st_block_size[c] + processed;
            size = size - processed;
            st_buffer_ptr[c] = st_buffer_ptr[c] + processed;
            if (st_buffer_ptr[c] >= 5120) st_buffer_ptr[c] = st_buffer_ptr[c] - 5120;
            if (st_block_size[c] >= 1024)
            {
                st_block_size[c] = st_block_size[c] - 1024;
                st_ready[c] = st_ready[c] + 1;
            }
        }
    }

    void st_buffer(i32 c, bool freeze, bool glitch, f32 position, f32 pitch)
    {
        if (st_ready[c] == st_done[c]) return;
        // the block, windowed, into fft_in
        i32 source_ptr = st_process_ptr[c];
        for (i32 i = 0; (i < 4096); ++i)
        {
            pv_fft[i] = lut_sine_window_4096[i] * cast(pv_analysis[c * 5120 + source_ptr], f32);
            source_ptr = source_ptr + 1;
            if (source_ptr >= 5120) source_ptr = source_ptr - 5120;
        }
        fft_direct();
        ft_process(c, freeze, glitch, position, pitch);
        fft_inverse();
        i32 destination_ptr = st_process_ptr[c];
        f32 inverse_window_size = 1.0 / 8192.0;      // 1 / float(4096 * 4096 / 1024 >> 1)
        for (i32 i = 0; (i < 4096); ++i)
        {
            f32 s = pv_fft[4096 + i] * lut_sine_window_4096[i] * inverse_window_size;
            i32 x = cast(s, i32);
            if (i < 3072) x = x + cast(pv_synthesis[c * 5120 + destination_ptr], i32);
            pv_synthesis[c * 5120 + destination_ptr] = cast(clip16(x), i16);
            destination_ptr = destination_ptr + 1;
            if (destination_ptr >= 5120) destination_ptr = destination_ptr - 5120;
        }
        st_done[c] = st_done[c] + 1;
        st_process_ptr[c] = st_process_ptr[c] + 1024;
        if (st_process_ptr[c] >= 5120) st_process_ptr[c] = st_process_ptr[c] - 5120;
    }

    // ---------------------------------------------------------------- PhaseVocoder
    void pv_init(i32 num_channels)
    {
        pv_num_channels = num_channels;
        // what the buffers leave for textures (PhaseVocoder::Init's allocator arithmetic):
        // 7 in mono, 3 per channel in stereo; the last one holds the phases
        pv_num_textures = num_channels == 1 ? 6 : 2;
        kWarpPolynomials = [10.5882, -14.8824, 5.29412, 0.0,
                            -7.3333, 9.0, -1.79167, 0.125,
                            0.0, 0.0, 1.0, 0.0,
                            0.0, 0.5, 0.5, 0.0,
                            -7.3333, 9.5, -2.416667, 0.25,
                            -7.3333, 9.5, -2.416667, 0.25];
        fft_init();
        for (i32 c = 0; (c < num_channels); ++c)
        {
            st_reset(c);
            ft_init(c);
        }
    }

    void pv_buffer(bool freeze, bool glitch, f32 position, f32 pitch)
    {
        for (i32 c = 0; (c < pv_num_channels); ++c) st_buffer(c, freeze, glitch, position, pitch);
    }
