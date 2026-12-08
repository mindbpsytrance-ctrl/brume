// stmlib/dsp/filter.h (Emilie Gillet, MIT): Svf, set_f_q<FREQUENCY_FAST> (copied from the
// Plaits port, plaits/nitro/lib/stmlib_filter.nitro.inc). Up to 6 instances: GranularProcessor's
// fb_filter_ 0 1, lp_filter_ 2 3, hp_filter_ 4 5. svf_tick runs one sample and leaves
// hp / bp / lp in svf_hp, svf_bp, svf_lp. The tan constants are the float values the C++
// computes in double (3.260e-01f * M_PI^3, 1.823e-01f * M_PI^5), to 9 significant digits.

    const f32 kPiF = 3.14159274;

    f32 tan_dirty(f32 f) { return f * (kPiF + 11.5839453 * f * f); }
    f32 tan_fast(f32 f)
    {
        f32 f2 = f * f;
        return f * (kPiF + f2 * (10.1080465 + 55.7873878 * f2));
    }

    f32[6] svf_g;
    f32[6] svf_r;
    f32[6] svf_h;
    f32[6] svf_state_1;
    f32[6] svf_state_2;
    f32 svf_hp = 0.0;
    f32 svf_bp = 0.0;
    f32 svf_lp = 0.0;

    // set_g_q, and set_f_q<approximation> with g = tan_<approximation>(f)
    void svf_set_g_q(i32 k, f32 g, f32 resonance)
    {
        svf_g[k] = g;
        f32 r = 1.0 / resonance;
        svf_r[k] = r;
        svf_h[k] = 1.0 / (1.0 + r * g + g * g);
    }
    // Svf::set(const Svf& f)
    void svf_copy(i32 k, i32 from)
    {
        svf_g[k] = svf_g[from];
        svf_r[k] = svf_r[from];
        svf_h[k] = svf_h[from];
    }
    void svf_reset(i32 k)
    {
        svf_state_1[k] = 0.0;
        svf_state_2[k] = 0.0;
    }
    void svf_init(i32 k)
    {
        svf_set_g_q(k, tan_dirty(0.01), 100.0);
        svf_reset(k);
    }
    void svf_tick(i32 k, f32 in)
    {
        f32 g = svf_g[k];
        f32 s1 = svf_state_1[k];
        f32 s2 = svf_state_2[k];
        f32 hp = (in - svf_r[k] * s1 - g * s1 - s2) * svf_h[k];
        f32 bp = g * hp + s1;
        svf_state_1[k] = g * hp + bp;
        f32 lp = g * bp + s2;
        svf_state_2[k] = g * bp + lp;
        svf_hp = hp;
        svf_bp = bp;
        svf_lp = lp;
    }
