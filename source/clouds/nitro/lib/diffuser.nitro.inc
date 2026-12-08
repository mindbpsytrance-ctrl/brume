// clouds/dsp/fx/diffuser.h (Emilie Gillet, MIT): FxEngine<2048, FORMAT_32_BIT>, two chains of
// four all-passes (left: 126 180 269 444, right: 151 205 245 405). Delay-line bases from the
// Reserve<> chain: 0 127 308 578 | 1023 1175 1381 1627.
// Diffuser::Init = df_init(); set_amount + Process(in_out, size) = df_set_amount() then
// df_tick() on io_l / io_r for each frame.

@FX_ENGINE dfe 2048 f32@

    f32 df_amount = 0.0;

    void df_init() { dfe_clear(); }
    void df_set_amount(f32 amount) { df_amount = amount; }

    void df_tick()
    {
        f32 kap = 0.625;
        dfe_start();
        f32 wet = 0.0;
        dfe_read_value(io_l, 1.0);
        dfe_read(0 + 126 - 1, kap);
        dfe_write_all_pass(0, -kap);
        dfe_read(127 + 180 - 1, kap);
        dfe_write_all_pass(127, -kap);
        dfe_read(308 + 269 - 1, kap);
        dfe_write_all_pass(308, -kap);
        dfe_read(578 + 444 - 1, kap);
        dfe_write_all_pass(578, -kap);
        wet = dfe_acc;
        dfe_acc = dfe_acc * 0.0;
        io_l = io_l + df_amount * (wet - io_l);
        dfe_read_value(io_r, 1.0);
        dfe_read(1023 + 151 - 1, kap);
        dfe_write_all_pass(1023, -kap);
        dfe_read(1175 + 205 - 1, kap);
        dfe_write_all_pass(1175, -kap);
        dfe_read(1381 + 245 - 1, kap);
        dfe_write_all_pass(1381, -kap);
        dfe_read(1627 + 405 - 1, kap);
        dfe_write_all_pass(1627, -kap);
        wet = dfe_acc;
        dfe_acc = dfe_acc * 0.0;
        io_r = io_r + df_amount * (wet - io_r);
    }
