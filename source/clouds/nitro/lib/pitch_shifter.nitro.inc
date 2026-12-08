// clouds/dsp/fx/pitch_shifter.h (Emilie Gillet, MIT): two-tap crossfading delay on
// FxEngine<4096, FORMAT_16_BIT>, delay lines left (base 0) and right (base 2048), 2047 each.
// Upstream gives Init() the correlator's memory (the two are never used in the same mode);
// here it has its own.

@FX_ENGINE pse 4096 16@

    f32 ps_phase = 0.0;
    f32 ps_ratio = 0.0;
    f32 ps_size = 0.0;

    void ps_init()
    {
        pse_clear();
        ps_phase = 0.0;
        ps_size = 2047.0;
    }
    void ps_clear() { pse_clear(); }
    void ps_set_ratio(f32 ratio) { ps_ratio = ratio; }
    void ps_set_size(f32 size)
    {
        f32 target_size = 128.0 + 1919.0 * size * size * size;   // (2047 - 128) * size^3
        ps_size = ps_size + 0.05 * (target_size - ps_size);
    }

    void ps_tick()
    {
        pse_start();
        ps_phase = ps_phase + (1.0 - ps_ratio) / ps_size;
        if (ps_phase >= 1.0) ps_phase = ps_phase - 1.0;
        if (ps_phase <= 0.0) ps_phase = ps_phase + 1.0;
        f32 tri = 2.0 * (ps_phase >= 0.5 ? 1.0 - ps_phase : ps_phase);
        f32 phase = ps_phase * ps_size;
        f32 half = phase + ps_size * 0.5;
        if (half >= ps_size) half = half - ps_size;
        pse_read_value(io_l, 1.0);
        pse_write(0, 0.0);
        pse_interpolate(0, phase, tri);
        pse_interpolate(0, half, 1.0 - tri);
        io_l = pse_acc;
        pse_acc = pse_acc * 0.0;
        pse_read_value(io_r, 1.0);
        pse_write(2048, 0.0);
        pse_interpolate(2048, phase, tri);
        pse_interpolate(2048, half, 1.0 - tri);
        io_r = pse_acc;
        pse_acc = pse_acc * 0.0;
    }
