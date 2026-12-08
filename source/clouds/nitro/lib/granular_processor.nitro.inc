// clouds/dsp/granular_processor.cc (Emilie Gillet, MIT): GranularProcessor, one instance.
// Needs common, units, mu_law, svf, src, audio_buffer, looping_sample_player, diffuser,
// reverb, pitch_shifter, granular_sample_player. Implemented modes: granular (0), looping
// delay (2). Others render silence.
//
// The caller fills gp_dry_l/r[0..32) with the input (int16 / 32768, as the codec gives it),
// sets the gp_ parameters, then calls gp_process() (writes gp_res_l/r = int16 / 32768) and
// gp_prepare() (the module's main loop, once per block as clouds/test does).

    // Parameters (clouds/dsp/parameters.h)
    f32 gp_position = 0.0;
    f32 gp_size = 0.0;
    f32 gp_pitch = 0.0;
    f32 gp_density = 0.0;
    f32 gp_texture = 0.0;
    f32 gp_dry_wet = 0.0;
    f32 gp_stereo_spread = 0.0;
    f32 gp_feedback = 0.0;
    f32 gp_reverb = 0.0;
    bool gp_freeze = false;
    bool gp_trigger = false;

    f32[32] gp_dry_l;
    f32[32] gp_dry_r;
    f32[32] gp_res_l;
    f32[32] gp_res_r;
    f32[32] gp_wet_l;   // out_
    f32[32] gp_wet_r;
    f32[32] gp_fb_l;    // fb_
    f32[32] gp_fb_r;

    i32 gp_playback_mode = 0;
    bool gp_gate = false;          // the TRIG input held high (spectral mode: glitches)
    i32 gp_previous_playback_mode = 4;   // PLAYBACK_MODE_LAST
    i32 gp_num_channels = 2;
    bool gp_low_fidelity = false;
    bool gp_silence = false;
    bool gp_reset_buffers = true;
    f32 gp_freeze_lp = 0.0;              // never initialized upstream: static RAM, zero
    f32 gp_dry_wet_state = 0.0;

    f32 gp_sample_rate() { return gp_low_fidelity ? 16000.0 : 32000.0; }

    void gp_reset_filters()
    {
        for (i32 k = 0; (k < 6); ++k) svf_init(k);
    }
    void gp_init()
    {
        gp_num_channels = 2;
        gp_low_fidelity = false;
        src_init();
        gp_reset_filters();
        gp_previous_playback_mode = 4;
        gp_reset_buffers = true;
        gp_dry_wet_state = 0.0;
        for (i32 i = 0; (i < 32); ++i)
        {
            gp_fb_l[i] = 0.0;
            gp_fb_r[i] = 0.0;
        }
    }
    void gp_set_quality(i32 quality)
    {
        i32 num_channels = (quality & 1) != 0 ? 1 : 2;
        bool low_fidelity = (quality >> 1) != 0;
        gp_reset_buffers = gp_reset_buffers || gp_num_channels != num_channels;
        gp_num_channels = num_channels;
        gp_reset_buffers = gp_reset_buffers || low_fidelity != gp_low_fidelity;
        gp_low_fidelity = low_fidelity;
    }

    // ProcessGranular: n frames from the input (src_in, or src_half at low fidelity) into
    // gp_wet (or src_half).
    void gp_process_granular(i32 n)
    {
        if (gp_playback_mode != 3)
        {
            for (i32 c = 0; (c < gp_num_channels); ++c)
            {
                for (i32 i = 0; (i < n); ++i)
                {
                    if (gp_low_fidelity) ab_in[i] = c == 0 ? src_half_l[i] : src_half_r[i];
                    else ab_in[i] = c == 0 ? src_in_l[i] : src_in_r[i];
                }
                ab_write_fade(c, n, !gp_freeze);
            }
        }
        if (gp_playback_mode == 0)
        {
            // DENSITY and TEXTURE are meta parameters in granular mode.
            bool deterministic = gp_density < 0.5;
            f32 overlap = 0.0;
            if (gp_density >= 0.53) overlap = (gp_density - 0.53) * 2.12;
            else if (gp_density <= 0.47) overlap = (0.47 - gp_density) * 2.12;
            f32 window_shape = gp_texture < 0.75 ? gp_texture * 1.333 : 1.0;
            gsp_play(n, gp_position, gp_size, gp_pitch, gp_stereo_spread, gp_trigger, overlap, window_shape, deterministic);
            for (i32 i = 0; (i < n); ++i)
            {
                lsp_out_l[i] = gsp_out_l[i];
                lsp_out_r[i] = gsp_out_r[i];
            }
        }
        else if (gp_playback_mode == 2)
        {
            lsp_play(n, gp_position, gp_size, gp_pitch, gp_freeze, gp_trigger);
        }
        else if (gp_playback_mode == 3)
        {
            // In spectral mode, the parameters are mapped onto the phase vocoder's.
            pv_quantization = gp_texture;
            pv_refresh_rate = 0.01 + 0.99 * gp_density;
            f32 warp = gp_size - 0.5;
            pv_warp = 4.0 * warp * warp * warp + 0.5;
            f32 randomization = gp_density - 0.5;
            randomization = randomization * (randomization * 4.2);
            randomization = randomization - 0.05;
            pv_phase_randomization = constrain(randomization, 0.0, 1.0);
            for (i32 c = 0; (c < gp_num_channels); ++c)
            {
                for (i32 i = 0; (i < n); ++i)
                {
                    if (gp_low_fidelity) pv_in[i] = c == 0 ? src_half_l[i] : src_half_r[i];
                    else pv_in[i] = c == 0 ? src_in_l[i] : src_in_r[i];
                }
                st_process(c, n);
                for (i32 i = 0; (i < n); ++i)
                {
                    if (c == 0) lsp_out_l[i] = pv_out[i];
                    else lsp_out_r[i] = pv_out[i];
                }
            }
            if (gp_num_channels == 1)
            {
                for (i32 i = 0; (i < n); ++i) lsp_out_r[i] = lsp_out_l[i];
            }
        }
        else if (gp_playback_mode == 1)
        {
            ws_play(n, gp_position, gp_size, gp_pitch, gp_trigger);
            for (i32 i = 0; (i < n); ++i)
            {
                lsp_out_l[i] = ws_out_l[i];
                lsp_out_r[i] = ws_out_r[i];
            }
        }
        else
        {
            for (i32 i = 0; (i < n); ++i)
            {
                lsp_out_l[i] = 0.0;
                lsp_out_r[i] = 0.0;
            }
        }
        for (i32 i = 0; (i < n); ++i)
        {
            if (gp_low_fidelity)
            {
                src_half_l[i] = lsp_out_l[i];
                src_half_r[i] = lsp_out_r[i];
            }
            else
            {
                gp_wet_l[i] = lsp_out_l[i];
                gp_wet_r[i] = lsp_out_r[i];
            }
        }
    }

    // lut_xfade_in / lut_xfade_out have 17 entries; upstream's index 17 (dry_wet = 1 + ulp)
    // reads past the table with a weight close to 0: here, the last entry.
    f32 gp_xfade(bool fade_in, f32 value)
    {
        f32 index = value * 16.0;
        i32 i = cast(index, i32);
        f32 f = index - cast(i, f32);
        i32 j = i + 1 < 16 ? i + 1 : 16;
        f32 a = fade_in ? lut_xfade_in[i] : lut_xfade_out[i];
        f32 b = fade_in ? lut_xfade_in[j] : lut_xfade_out[j];
        return a + (b - a) * f;
    }

    // Process() up to the reverb: gp_wet = what upstream mixes as out_ (before post_gain and
    // the dry/wet crossfade). Returns false (and gp_wet = 0) while upstream outputs silence.
    bool gp_render_wet()
    {
        if (gp_silence || gp_reset_buffers || gp_previous_playback_mode != gp_playback_mode)
        {
            for (i32 i = 0; (i < 32); ++i)
            {
                gp_wet_l[i] = 0.0;
                gp_wet_r[i] = 0.0;
            }
            return false;
        }
        for (i32 i = 0; (i < 32); ++i)
        {
            src_in_l[i] = gp_dry_l[i];
            src_in_r[i] = gp_dry_r[i];
        }
        if (gp_num_channels == 1)
        {
            for (i32 i = 0; (i < 32); ++i)
            {
                src_in_l[i] = (src_in_l[i] + src_in_r[i]) * 0.5;
                src_in_r[i] = src_in_l[i];
            }
        }

        // Feedback, high-passed.
        gp_freeze_lp = gp_freeze_lp + 0.0005 * ((gp_freeze ? 1.0 : 0.0) - gp_freeze_lp);
        f32 feedback = gp_feedback;
        f32 cutoff = (20.0 + 100.0 * feedback * feedback) / gp_sample_rate();
        svf_set_g_q(0, tan_fast(cutoff), 1.0);
        svf_copy(1, 0);
        for (i32 i = 0; (i < 32); ++i)
        {
            svf_tick(0, gp_fb_l[i]);
            gp_fb_l[i] = svf_hp;
            svf_tick(1, gp_fb_r[i]);
            gp_fb_r[i] = svf_hp;
        }
        f32 fb_gain = feedback * (1.0 - gp_freeze_lp);
        for (i32 i = 0; (i < 32); ++i)
        {
            src_in_l[i] = src_in_l[i] + fb_gain * (soft_limit(fb_gain * 1.4 * gp_fb_l[i] + src_in_l[i]) - src_in_l[i]);
            src_in_r[i] = src_in_r[i] + fb_gain * (soft_limit(fb_gain * 1.4 * gp_fb_r[i] + src_in_r[i]) - src_in_r[i]);
        }

        if (gp_low_fidelity)
        {
            src_down_process();
            gp_process_granular(16);
            src_up_process();
            for (i32 i = 0; (i < 32); ++i)
            {
                gp_wet_l[i] = src_out_l[i];
                gp_wet_r[i] = src_out_r[i];
            }
        }
        else
        {
            gp_process_granular(32);
        }

        // Diffusion and pitch shifting.
        if (gp_playback_mode != 3)
        {
            f32 texture = gp_texture;
            f32 diffusion = gp_playback_mode == 0
                ? (texture > 0.75 ? (texture - 0.75) * 4.0 : 0.0)
                : gp_density;
            df_set_amount(diffusion);
            for (i32 i = 0; (i < 32); ++i)
            {
                io_l = gp_wet_l[i];
                io_r = gp_wet_r[i];
                df_tick();
                gp_wet_l[i] = io_l;
                gp_wet_r[i] = io_r;
            }
        }
        if (gp_playback_mode == 2 && (!gp_freeze || lsp_synchronized))
        {
            ps_set_ratio(semitones_to_ratio(gp_pitch));
            ps_set_size(gp_size);
            for (i32 i = 0; (i < 32); ++i)
            {
                io_l = gp_wet_l[i];
                io_r = gp_wet_r[i];
                ps_tick();
                gp_wet_l[i] = io_l;
                gp_wet_r[i] = io_r;
            }
        }

        // Filters.
        if (gp_playback_mode == 2 || gp_playback_mode == 1)
        {
            f32 c = gp_texture;
            f32 lp_cutoff = 0.5 * semitones_to_ratio((c < 0.5 ? c - 0.5 : 0.0) * 216.0);
            f32 hp_cutoff = 0.25 * semitones_to_ratio((c < 0.5 ? -0.5 : c - 1.0) * 216.0);
            lp_cutoff = constrain(lp_cutoff, 0.0, 0.499);
            hp_cutoff = constrain(hp_cutoff, 0.0, 0.499);
            f32 lpq = 1.0 + 3.0 * (1.0 - feedback) * (0.5 - lp_cutoff);
            svf_set_g_q(2, tan_fast(lp_cutoff), lpq);
            svf_copy(3, 2);
            svf_set_g_q(4, tan_fast(hp_cutoff), 1.0);
            svf_copy(5, 4);
            for (i32 i = 0; (i < 32); ++i)
            {
                svf_tick(2, gp_wet_l[i]);
                gp_wet_l[i] = svf_lp;
                svf_tick(3, gp_wet_r[i]);
                gp_wet_r[i] = svf_lp;
            }
            for (i32 i = 0; (i < 32); ++i)
            {
                svf_tick(4, gp_wet_l[i]);
                gp_wet_l[i] = svf_hp;
                svf_tick(5, gp_wet_r[i]);
                gp_wet_r[i] = svf_hp;
            }
        }

        // What is fed back (the reverb is not).
        for (i32 i = 0; (i < 32); ++i)
        {
            gp_fb_l[i] = gp_wet_l[i];
            gp_fb_r[i] = gp_wet_r[i];
        }

        f32 reverb_amount = gp_reverb * 0.95;
        reverb_amount = reverb_amount + gp_feedback * (2.0 - gp_feedback) * gp_freeze_lp;
        reverb_amount = constrain(reverb_amount, 0.0, 1.0);
        rv_amount = reverb_amount * 0.54;
        rv_diffusion = 0.7;
        rv_time = 0.35 + 0.63 * reverb_amount;
        rv_input_gain = 0.2;
        rv_lp = 0.6 + 0.37 * gp_feedback;
        for (i32 i = 0; (i < 32); ++i)
        {
            io_l = gp_wet_l[i];
            io_r = gp_wet_r[i];
            rv_tick();
            gp_wet_l[i] = io_l;
            gp_wet_r[i] = io_r;
        }
        return true;
    }

    // The whole Process(): gp_dry -> gp_res (int16 / 32768).
    void gp_process()
    {
        if (!gp_render_wet())
        {
            for (i32 i = 0; (i < 32); ++i)
            {
                gp_res_l[i] = 0.0;
                gp_res_r[i] = 0.0;
            }
            return;
        }
        // Dry / wet (ParameterInterpolator over the block), post gain 1.2, SoftConvert.
        f32 value = gp_dry_wet_state;
        f32 increment = (gp_dry_wet - gp_dry_wet_state) / 32.0;
        for (i32 i = 0; (i < 32); ++i)
        {
            value = value + increment;
            f32 fade_in = gp_xfade(true, value);
            f32 fade_out = gp_xfade(false, value);
            f32 l = gp_dry_l[i] * fade_out;
            f32 r = gp_dry_r[i] * fade_out;
            l = l + gp_wet_l[i] * 1.2 * fade_in;
            r = r + gp_wet_r[i] * 1.2 * fade_in;
            gp_res_l[i] = cast(soft_convert(l), f32) / 32768.0;
            gp_res_r[i] = cast(soft_convert(r), f32) / 32768.0;
        }
        gp_dry_wet_state = value;
    }

    void gp_prepare()
    {
        bool changed = gp_previous_playback_mode != gp_playback_mode;
        bool benign = gp_previous_playback_mode != 3 && gp_playback_mode != 3 && gp_previous_playback_mode != 4;
        if (!gp_reset_buffers && changed && benign)
        {
            gp_reset_filters();
            ps_clear();
            cr_clear();     // the same memory as the pitch shifter's
            gp_previous_playback_mode = gp_playback_mode;
        }
        if ((changed && !benign) || gp_reset_buffers) gp_freeze = false;
        if (gp_reset_buffers || (changed && !benign))
        {
            df_init();
            rv_init();
            cr_init();
            ps_init();
            cr_clear();     // PitchShifter::Init clears the memory it shares with the correlator
            if (gp_playback_mode != 3)
            {
                // stereo: 65408 bytes per channel; mono: 118784 bytes
                i32 bytes = gp_num_channels == 1 ? 118784 : 65408;
                for (i32 c = 0; (c < gp_num_channels); ++c)
                {
                    ab_init(c, gp_low_fidelity, gp_low_fidelity ? bytes : bytes >> 1);
                }
                lsp_init(gp_num_channels);
                gsp_init(gp_num_channels, (gp_num_channels == 1 ? 40 : 32) * (gp_low_fidelity ? 23 : 16) >> 4);
                ws_init(gp_num_channels);
            }
            else
            {
                pv_init(gp_num_channels);
            }
            gp_reset_buffers = false;
            gp_previous_playback_mode = gp_playback_mode;
        }
        if (gp_playback_mode == 3)
        {
            pv_buffer(gp_freeze, gp_gate, gp_position, gp_pitch);
        }
        else if (gp_playback_mode == 1)
        {
            ws_load_correlator();
            cr_evaluate_some_candidates();
        }
    }
