// clouds/dsp/fx/reverb.h (Emilie Gillet, MIT): Griesinger / Dattorro topology on
// FxEngine<16384, FORMAT_12_BIT>. Delay lines (Reserve chain 113 162 241 399 1653 2038 3411
// 1913 1663 4782), bases: ap1 0, ap2 114, ap3 277, ap4 519, dap1a 919, dap1b 2573,
// del1 4612, dap2a 8024, dap2b 9938, del2 11602.
// Reverb::Process(in_out, size) = rv_tick() on io_l / io_r for each frame (the set_* values
// are read once per Process call upstream; here they are members, set between blocks).

@FX_ENGINE rve 16384 12@

    f32 rv_amount = 0.0;
    f32 rv_input_gain = 0.0;
    f32 rv_time = 0.0;
    f32 rv_diffusion = 0.0;
    f32 rv_lp = 0.0;
    f32 rv_lp_decay_1 = 0.0;   // never initialized upstream: static RAM, zero
    f32 rv_lp_decay_2 = 0.0;

    // 32000.0f in `0.3f / 32000.0f`: a call keeps the division in f32 at run time (the front
    // end would fold 0.3 / 32000 in double).
    f32 rv_lfo_rate() { return 32000.0; }

    void rv_init()
    {
        rve_clear();
        rve_set_lfo_frequency(0, 0.5 / rv_lfo_rate());
        rve_set_lfo_frequency(1, 0.3 / rv_lfo_rate());
        rv_lp = 0.7;
        rv_diffusion = 0.625;
        rv_lp_decay_1 = 0.0;
        rv_lp_decay_2 = 0.0;
    }

    void rv_tick()
    {
        f32 kap = rv_diffusion;
        f32 klp = rv_lp;
        f32 krt = rv_time;
        f32 amount = rv_amount;
        f32 gain = rv_input_gain;
        f32 wet = 0.0;
        f32 apout = 0.0;
        rve_start();
        // Smear AP1 inside the loop.
        rve_interpolate_lfo(0, 10.0, 0, 60.0, 1.0);
        rve_write(0 + 100, 0.0);
        rve_read_value(io_l + io_r, gain);
        // Diffuse through 4 allpasses.
        rve_read(0 + 113 - 1, kap);
        rve_write_all_pass(0, -kap);
        rve_read(114 + 162 - 1, kap);
        rve_write_all_pass(114, -kap);
        rve_read(277 + 241 - 1, kap);
        rve_write_all_pass(277, -kap);
        rve_read(519 + 399 - 1, kap);
        rve_write_all_pass(519, -kap);
        apout = rve_acc;
        // Main reverb loop.
        rve_load(apout);
        rve_interpolate_lfo(11602, 4680.0, 1, 100.0, krt);
        rv_lp_decay_1 = rv_lp_decay_1 + klp * (rve_acc - rv_lp_decay_1);
        rve_acc = rv_lp_decay_1;
        rve_read(919 + 1653 - 1, -kap);
        rve_write_all_pass(919, kap);
        rve_read(2573 + 2038 - 1, kap);
        rve_write_all_pass(2573, -kap);
        rve_write(4612, 2.0);
        wet = rve_acc;
        rve_acc = rve_acc * 0.0;
        io_l = io_l + (wet - io_l) * amount;
        rve_load(apout);
        rve_read(4612 + 3411 - 1, krt);
        rv_lp_decay_2 = rv_lp_decay_2 + klp * (rve_acc - rv_lp_decay_2);
        rve_acc = rv_lp_decay_2;
        rve_read(8024 + 1913 - 1, kap);
        rve_write_all_pass(8024, -kap);
        rve_read(9938 + 1663 - 1, -kap);
        rve_write_all_pass(9938, kap);
        rve_write(11602, 2.0);
        wet = rve_acc;
        rve_acc = rve_acc * 0.0;
        io_r = io_r + (wet - io_r) * amount;
    }
