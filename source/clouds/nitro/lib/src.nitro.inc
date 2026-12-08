// clouds/dsp/sample_rate_converter.h (Emilie Gillet, MIT): SampleRateConverter<-2, 45,
// src_filter_1x_2_45> (src_down) and <+2, 45, ...> (src_up), stereo. The history is the
// upstream double-length ring (history[p] and history[p + 45] hold the same frame, so the
// 45 taps read contiguously). src_down_process: src_in_l/r[0..32) -> src_half_l/r[0..16);
// src_up_process: src_half_l/r[0..16) -> src_out_l/r[0..32).

    f32[32] src_in_l;
    f32[32] src_in_r;
    f32[16] src_half_l;
    f32[16] src_half_r;
    f32[32] src_out_l;
    f32[32] src_out_r;
    f32[90] srcd_hist_l;
    f32[90] srcd_hist_r;
    i32 srcd_ptr = 44;
    f32[90] srcu_hist_l;
    f32[90] srcu_hist_r;
    i32 srcu_ptr = 44;

    void src_init()
    {
        for (i32 i = 0; (i < 90); ++i)
        {
            srcd_hist_l[i] = 0.0;
            srcd_hist_r[i] = 0.0;
            srcu_hist_l[i] = 0.0;
            srcu_hist_r[i] = 0.0;
        }
        srcd_ptr = 44;
        srcu_ptr = 44;
    }

    void src_down_process()
    {
        i32 p = srcd_ptr;
        for (i32 o = 0; (o < 16); ++o)
        {
            for (i32 c = 0; (c < 2); ++c)
            {
                f32 l = src_in_l[2 * o + c];
                f32 r = src_in_r[2 * o + c];
                srcd_hist_l[p + 45] = l;
                srcd_hist_l[p] = l;
                srcd_hist_r[p + 45] = r;
                srcd_hist_r[p] = r;
                p = p - 1;
                if (p < 0) p = p + 45;
            }
            f32 y_l = 0.0;
            f32 y_r = 0.0;
            for (i32 j = 0; (j < 45); ++j)
            {
                f32 h = src_filter_1x_2_45[j];
                y_l = y_l + srcd_hist_l[p + 1 + j] * h;
                y_r = y_r + srcd_hist_r[p + 1 + j] * h;
            }
            src_half_l[o] = y_l * 1.0;
            src_half_r[o] = y_r * 1.0;
        }
        srcd_ptr = p;
    }

    void src_up_process()
    {
        i32 p = srcu_ptr;
        for (i32 n = 0; (n < 16); ++n)
        {
            f32 l = src_half_l[n];
            f32 r = src_half_r[n];
            srcu_hist_l[p + 45] = l;
            srcu_hist_l[p] = l;
            srcu_hist_r[p + 45] = r;
            srcu_hist_r[p] = r;
            p = p - 1;
            if (p < 0) p = p + 45;
            for (i32 i = 0; (i < 2); ++i)
            {
                f32 y_l = 0.0;
                f32 y_r = 0.0;
                i32 x = p + 1;
                i32 j = i;
                while (j < 45)
                {
                    f32 h = src_filter_1x_2_45[j];
                    y_l = y_l + srcu_hist_l[x] * h;
                    y_r = y_r + srcu_hist_r[x] * h;
                    x = x + 1;
                    j = j + 2;
                }
                src_out_l[2 * n + i] = y_l * 2.0;
                src_out_r[2 * n + i] = y_r * 2.0;
            }
        }
        srcu_ptr = p;
    }
