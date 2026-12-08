// clouds/dsp/looping_sample_player.h (Emilie Gillet, MIT): LoopingSamplePlayer (one instance),
// reading the AudioBuffer (audio_buffer.nitro.inc). lsp_play(size, ...) renders size frames
// into lsp_out_l / lsp_out_r (mono: the left channel on both).

    f32[32] lsp_out_l;
    f32[32] lsp_out_r;
    f32 lsp_phase = 0.0;
    f32 lsp_current_delay = 0.0;
    f32 lsp_loop_point = 0.0;
    f32 lsp_loop_duration = 0.0;
    f32 lsp_tail_start = 0.0;      // never initialized upstream: static RAM, zero
    f32 lsp_tail_duration = 1.0;
    f32 lsp_loop_reset = 0.0;      // never initialized upstream
    bool lsp_synchronized = false;
    i32 lsp_num_channels = 2;
    i32 lsp_tap_delay = 0;
    i32 lsp_tap_delay_counter = 0;

    void lsp_init(i32 num_channels)
    {
        lsp_num_channels = num_channels;
        lsp_phase = 0.0;
        lsp_current_delay = 0.0;
        lsp_loop_point = 0.0;
        lsp_loop_duration = 0.0;
        lsp_tap_delay = 0;
        lsp_tap_delay_counter = 0;
        lsp_synchronized = false;
        lsp_tail_duration = 1.0;
    }

    void lsp_read(i32 n, i32 position, f32 gain, bool add)
    {
        i32 integral = position >> 12;
        i32 fractional = (position << 4) & 65535;
        f32 l = ab_read_hermite(0, integral, fractional);
        f32 r = l;
        if (lsp_num_channels == 2) r = ab_read_hermite(1, integral, fractional);
        if (add)
        {
            lsp_out_l[n] = lsp_out_l[n] + l * gain;
            lsp_out_r[n] = lsp_out_r[n] + r * gain;
        }
        else
        {
            lsp_out_l[n] = l * gain;
            lsp_out_r[n] = r * gain;
        }
    }

    void lsp_play(i32 size, f32 position, f32 size_param, f32 pitch, bool freeze, bool trigger)
    {
        i32 max_delay = cast(cast(ab_size, f32) - 64.0, i32);
        lsp_tap_delay_counter = lsp_tap_delay_counter + size;
        if (lsp_tap_delay_counter > max_delay)
        {
            lsp_tap_delay = 0;
            lsp_tap_delay_counter = 0;
            lsp_synchronized = false;
        }
        if (trigger)
        {
            lsp_tap_delay = lsp_tap_delay_counter;
            lsp_tap_delay_counter = 0;
            lsp_synchronized = lsp_tap_delay > 128;
            lsp_loop_reset = lsp_phase;
            lsp_phase = 0.0;
        }

        if (!freeze)
        {
            for (i32 n = 0; (n < size); ++n)
            {
                i32 remaining = size - 1 - n;
                f32 target_delay = position * cast(max_delay, f32);
                if (lsp_synchronized) target_delay = cast(lsp_tap_delay, f32);
                f32 error = target_delay - lsp_current_delay;
                f32 delay = lsp_current_delay + 0.00005 * error;
                lsp_current_delay = delay;
                i32 delay_int = (ab_head[0] - 4 - remaining + ab_size) << 12;
                delay_int = delay_int - cast(delay * 4096.0, i32);
                // (gain 1.0: l * 1.0 is l)
                lsp_read(n, delay_int, 1.0, false);
            }
            lsp_phase = 0.0;
        }
        else
        {
            f32 loop_point = position * cast(max_delay, f32) * 15.0 / 16.0;
            loop_point = loop_point + 64.0;
            f32 d = size_param;
            f32 loop_duration = (0.01 + 0.99 * d * d * d) * cast(max_delay, f32);
            if (lsp_synchronized) loop_duration = cast(lsp_tap_delay, f32);
            if (loop_point + loop_duration >= cast(max_delay, f32))
            {
                loop_point = cast(max_delay, f32) - loop_duration;
            }
            f32 phase_increment = lsp_synchronized ? 1.0 : semitones_to_ratio(pitch);

            for (i32 n = 0; (n < size); ++n)
            {
                if (lsp_phase >= lsp_loop_duration || lsp_phase == 0.0)
                {
                    if (lsp_phase >= lsp_loop_duration) lsp_loop_reset = lsp_loop_duration;
                    if (lsp_loop_reset >= lsp_loop_duration) lsp_loop_reset = lsp_loop_duration;
                    lsp_tail_start = lsp_loop_duration - lsp_loop_reset + lsp_loop_point;
                    lsp_phase = 0.0;
                    f32 t = 64.0 * phase_increment;
                    lsp_tail_duration = t < 64.0 ? t : 64.0;   // std::min(64, t)
                    lsp_loop_point = loop_point;
                    lsp_loop_duration = loop_duration;
                }
                lsp_phase = lsp_phase + phase_increment;

                f32 gain = 1.0;
                if (lsp_tail_duration != 0.0)
                {
                    gain = constrain(lsp_phase / lsp_tail_duration, 0.0, 1.0);
                }
                i32 delay_int = (ab_head[0] - 4 + ab_size) << 12;
                i32 pos = delay_int - cast((lsp_loop_duration - lsp_phase + lsp_loop_point) * 4096.0, i32);
                lsp_read(n, pos, gain, false);
                if (gain != 1.0)
                {
                    f32 tail_gain = 1.0 - gain;
                    i32 tail_pos = delay_int - cast((-lsp_phase + lsp_tail_start) * 4096.0, i32);
                    lsp_read(n, tail_pos, tail_gain, true);
                }
            }
        }
    }
