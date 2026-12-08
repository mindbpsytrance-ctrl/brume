// clouds/dsp/granular_sample_player.h and grain.h (Emilie Gillet, MIT): GranularSamplePlayer
// with its 64 Grains, one instance. Grain k's members are gr_*[k]. Needs common (rng_*,
// fast_rsqrt_carmack), units, audio_buffer.
//
// gsp_play(n, ...) renders n frames into gsp_out_l/r from the audio buffer (channel 0, and 1
// in stereo), after the processor wrote this block into it (ab_head is past the block).
//
// Sync (Brume's, not upstream): gsp_sync_size > 0 sets the grain length in samples instead of
// SIZE, gsp_sync_offset >= 0 how far behind the play head's span the grain reads instead of
// POSITION * available; each halved until it fits. Off (0 / -1), the code is upstream's.
//
// Tables read one entry past their end with weight 0 at the top of their range
// (lut_grain_size at size 1, lut_window at gain 1): the last entry is used instead (same value).

    f32[32] gsp_out_l;
    f32[32] gsp_out_r;
    f32[32] gsp_envelope;        // envelope_buffer_
    i32[64] gsp_available;       // available_grains_

    i32 gsp_max_num_grains = 0;
    i32 gsp_num_midfi_grains = 0;
    i32 gsp_num_channels = 2;
    f32 gsp_num_grains = 0.0;
    f32 gsp_gain_normalization = 1.0;
    f32 gsp_grain_size_hint = 1024.0;
    f32 gsp_grain_rate_phasor = 0.0;   // never initialized upstream: static RAM, zero
    f32 gsp_sync_size = 0.0;
    f32 gsp_sync_offset = -1.0;

    // Grain
    i32[64] gr_first_sample;
    i32[64] gr_width;
    i32[64] gr_phase;
    i32[64] gr_phase_increment;
    i32[64] gr_pre_delay;
    f32[64] gr_envelope_smoothness;
    f32[64] gr_envelope_slope;
    f32[64] gr_envelope_phase;
    f32[64] gr_envelope_phase_increment;
    f32[64] gr_gain_l;
    f32[64] gr_gain_r;
    bool[64] gr_active;
    i32[64] gr_quality;          // 0 low (ZOH), 1 medium (linear), 2 high (Hermite)

    void gsp_init(i32 num_channels, i32 max_num_grains)
    {
        gsp_max_num_grains = max_num_grains;
        gsp_num_midfi_grains = 3 * max_num_grains / 4;
        gsp_gain_normalization = 1.0;
        for (i32 i = 0; (i < 64); ++i)
        {
            gr_active[i] = false;
            gr_envelope_phase[i] = 2.0;
        }
        gsp_num_grains = 0.0;
        gsp_num_channels = num_channels;
        gsp_grain_size_hint = 1024.0;
        gsp_sync_size = 0.0;
        gsp_sync_offset = -1.0;
    }

    f32 gsp_lut_grain_size(f32 value)
    {
        f32 index = value * 256.0;
        i32 i = cast(index, i32);
        f32 f = index - cast(i, f32);
        i32 j = i + 1 < 256 ? i + 1 : 256;
        f32 a = lut_grain_size[i];
        return a + (lut_grain_size[j] - a) * f;
    }
    f32 gsp_lut_window(f32 value)
    {
        f32 index = value * 4096.0;
        i32 i = cast(index, i32);
        f32 f = index - cast(i, f32);
        i32 j = i + 1 < 4096 ? i + 1 : 4096;
        f32 a = lut_window[i];
        return a + (lut_window[j] - a) * f;
    }
    f32 gsp_lut_sin(i32 offset, f32 value)
    {
        f32 index = value * 256.0;
        i32 i = cast(index, i32);
        f32 f = index - cast(i, f32);
        f32 a = lut_sin[offset + i];
        return a + (lut_sin[offset + i + 1] - a) * f;
    }

    void gr_start(i32 g, i32 pre_delay, i32 buffer_size, i32 start, i32 width, i32 phase_increment,
                  f32 window_shape, f32 gain_l, f32 gain_r, i32 quality)
    {
        gr_pre_delay[g] = pre_delay;
        gr_width[g] = width;
        gr_first_sample[g] = (start + buffer_size) % buffer_size;
        gr_phase_increment[g] = phase_increment;
        gr_phase[g] = 0;
        gr_envelope_phase[g] = 0.0;
        gr_envelope_phase_increment[g] = 2.0 / cast(width, f32);
        if (window_shape >= 0.5)
        {
            gr_envelope_smoothness[g] = (window_shape - 0.5) * 2.0;
            gr_envelope_slope[g] = 0.0;
        }
        else
        {
            gr_envelope_smoothness[g] = 0.0;
            gr_envelope_slope[g] = 0.5 / (window_shape + 0.01);
        }
        gr_active[g] = true;
        gr_gain_l[g] = gain_l;
        gr_gain_r[g] = gain_r;
        gr_quality[g] = quality;
    }

    // RenderEnvelope<use_lut, quality>(gsp_envelope + offset, size)
    void gr_render_envelope(i32 g, bool use_lut, i32 quality, i32 offset, i32 size)
    {
        f32 increment = gr_envelope_phase_increment[g];
        f32 smoothness = gr_envelope_smoothness[g];
        f32 slope = gr_envelope_slope[g];
        f32 phase = gr_envelope_phase[g];
        for (i32 k = 0; (k < size); ++k)
        {
            f32 gain = phase;
            gain = gain >= 1.0 ? 2.0 - gain : gain;
            if (use_lut)
            {
                if (quality == 2)
                {
                    f32 window = gsp_lut_window(gain);
                    gain = gain + smoothness * (window - gain);
                }
            }
            else
            {
                if (quality >= 1)
                {
                    gain = gain * slope;
                    if (gain >= 1.0) gain = 1.0;
                }
            }
            phase = phase + increment;
            if (phase >= 2.0)
            {
                gsp_envelope[offset + k] = -1.0;
                break;
            }
            gsp_envelope[offset + k] = gain;
        }
        gr_envelope_phase[g] = phase;
    }

    f32 gr_read(i32 c, i32 quality, i32 index, i32 fractional)
    {
        if (quality == 0) return ab_read_zoh(c, index);
        if (quality == 1) return ab_read_linear(c, index, fractional);
        return ab_read_hermite(c, index, fractional);
    }

    // OverlapAdd<num_channels, quality>(buffer, gsp_out, gsp_envelope, size)
    void gr_overlap_add(i32 g, i32 size_in)
    {
        if (!gr_active[g]) return;
        i32 size = size_in;
        i32 o = 0;
        while (gr_pre_delay[g] != 0 && size != 0)
        {
            o = o + 1;
            size = size - 1;
            gr_pre_delay[g] = gr_pre_delay[g] - 1;
        }
        i32 quality = gr_quality[g];
        gr_render_envelope(g, gr_envelope_smoothness[g] != 0.0, quality, 0, size);
        i32 phase_increment = gr_phase_increment[g];
        i32 first_sample = gr_first_sample[g];
        f32 gain_l = gr_gain_l[g];
        f32 gain_r = gr_gain_r[g];
        i32 phase = gr_phase[g];
        for (i32 k = 0; (k < size); ++k)
        {
            i32 sample_index = first_sample + (phase >> 16);
            f32 gain = gsp_envelope[k];
            if (gain == -1.0)
            {
                gr_active[g] = false;
                break;
            }
            f32 l = gr_read(0, quality, sample_index, phase & 65535) * gain;
            if (gsp_num_channels == 1)
            {
                gsp_out_l[o + k] = gsp_out_l[o + k] + l * gain_l;
                gsp_out_r[o + k] = gsp_out_r[o + k] + l * gain_r;
            }
            else
            {
                f32 r = gr_read(1, quality, sample_index, phase & 65535) * gain;
                gsp_out_l[o + k] = gsp_out_l[o + k] + (l * gain_l + r * (1.0 - gain_r));
                gsp_out_r[o + k] = gsp_out_r[o + k] + (r * gain_r + l * (1.0 - gain_l));
            }
            phase = phase + phase_increment;
        }
        gr_phase[g] = phase;
    }

    void gsp_schedule_grain(i32 g, f32 position, f32 size_param, f32 pitch, f32 window_shape,
                            f32 stereo_spread, i32 pre_delay, i32 buffer_size, i32 buffer_head,
                            i32 quality)
    {
        f32 grain_size = gsp_sync_size > 0.0 ? gsp_sync_size : gsp_lut_grain_size(size_param);
        f32 pitch_ratio = semitones_to_ratio(pitch);
        f32 inv_pitch_ratio = semitones_to_ratio(-pitch);
        f32 pan = 0.5 + stereo_spread * (rng_float() - 0.5);
        f32 gain_l = 0.0;
        f32 gain_r = 0.0;
        if (gsp_num_channels == 1)
        {
            gain_l = gsp_lut_sin(0, pan);
            gain_r = gsp_lut_sin(256, pan);
        }
        else
        {
            if (pan < 0.5)
            {
                gain_l = 1.0;
                gain_r = 2.0 * pan;
            }
            else
            {
                gain_r = 1.0;
                gain_l = 2.0 * (1.0 - pan);
            }
        }
        if (pitch_ratio > 1.0)
        {
            f32 limit = cast(buffer_size, f32) * 0.25 * inv_pitch_ratio;
            grain_size = limit < grain_size ? limit : grain_size;   // std::min(grain_size, limit)
        }
        if (gsp_sync_size > 0.0)
        {
            // both heads must fit in the buffer: halve the synced length until they do
            f32 room = cast(buffer_size, f32) * 0.95;
            while (grain_size * (pitch_ratio + 1.0) > room && grain_size > 64.0) grain_size = grain_size * 0.5;
        }
        f32 eaten_by_play_head = grain_size * pitch_ratio;
        f32 eaten_by_recording_head = grain_size;
        f32 available = 0.0;
        available = available + cast(buffer_size, f32);
        available = available - eaten_by_play_head;
        available = available - eaten_by_recording_head;
        i32 size = cast(grain_size, i32) & -2;
        f32 behind = position * available;
        if (gsp_sync_offset >= 0.0)
        {
            // synced: the grain starts reading gsp_sync_offset samples back (at pitch 0, it
            // replays what came in one division ago), halved until it fits the buffer
            f32 back = gsp_sync_offset;
            while (back - eaten_by_play_head > available && back > 1.0) back = back * 0.5;
            behind = back - eaten_by_play_head;
            if (behind < 0.0) behind = 0.0;
            if (behind > available) behind = available > 0.0 ? available : 0.0;
        }
        i32 start = buffer_head - cast(behind + eaten_by_play_head, i32);
        gr_start(g, pre_delay, buffer_size, start, size, cast(pitch_ratio * 65536.0, i32),
                 window_shape, gain_l, gain_r, quality);
        gsp_grain_size_hint = gsp_grain_size_hint + 0.1 * (grain_size - gsp_grain_size_hint);
    }

    // Play(buffer, parameters, out, size): parameters.granular.{overlap, window_shape,
    // use_deterministic_seed} as the processor derives them from DENSITY and TEXTURE.
    void gsp_play(i32 size, f32 position, f32 size_param, f32 pitch, f32 stereo_spread, bool trigger,
                  f32 overlap_param, f32 window_shape, bool deterministic)
    {
        f32 overlap = overlap_param;
        overlap = overlap * overlap * overlap;
        f32 target_num_grains = cast(gsp_max_num_grains, f32) * overlap;
        f32 p = target_num_grains / gsp_grain_size_hint;
        // grain_size_hint / 0 is +inf upstream (the phasor never reaches it); fast-math may not
        // keep infinities, so that case is tested before the division
        bool spacing = target_num_grains > 0.0;
        f32 space_between_grains = spacing ? gsp_grain_size_hint / target_num_grains : 0.0;
        if (deterministic) p = -1.0;
        else gsp_grain_rate_phasor = -1000.0;

        // FillAvailableGrainsList
        i32 num_available_grains = 0;
        for (i32 i = 0; (i < gsp_max_num_grains); ++i)
        {
            if (!gr_active[i])
            {
                gsp_available[num_available_grains] = i;
                num_available_grains = num_available_grains + 1;
            }
        }

        bool seed_trigger = trigger;
        i32 buffer_size = ab_size;
        i32 head = ab_head[0];
        for (i32 t = 0; (t < size); ++t)
        {
            gsp_grain_rate_phasor = gsp_grain_rate_phasor + 1.0;
            bool seed_probabilistic = rng_float() < p && target_num_grains > gsp_num_grains;
            bool seed_deterministic = spacing && gsp_grain_rate_phasor >= space_between_grains;
            bool seed = seed_probabilistic || seed_deterministic || seed_trigger;
            if (num_available_grains != 0 && seed)
            {
                num_available_grains = num_available_grains - 1;
                i32 index = gsp_available[num_available_grains];
                i32 quality = num_available_grains < gsp_num_midfi_grains ? 1 : 2;
                gsp_schedule_grain(index, position, size_param, pitch, window_shape, stereo_spread,
                                   t, buffer_size, head - size + t, quality);
                gsp_grain_rate_phasor = 0.0;
                seed_trigger = false;
            }
        }

        for (i32 i = 0; (i < size); ++i)
        {
            gsp_out_l[i] = 0.0;
            gsp_out_r[i] = 0.0;
        }
        for (i32 i = 0; (i < gsp_max_num_grains); ++i) gr_overlap_add(i, size);

        i32 active_grains = gsp_max_num_grains - num_available_grains;
        f32 error = cast(active_grains, f32) - gsp_num_grains;
        gsp_num_grains = gsp_num_grains + (error > 0.0 ? 0.9 : 0.2) * error;
        f32 gain_normalization = gsp_num_grains > 2.0 ? fast_rsqrt_carmack(gsp_num_grains - 1.0) : 1.0;
        f32 window_gain = 1.0 + 2.0 * window_shape;
        window_gain = constrain(window_gain, 1.0, 2.0);
        gain_normalization = gain_normalization * (1.0 + (window_gain - 1.0) * overlap_param);
        for (i32 t = 0; (t < size); ++t)
        {
            gsp_gain_normalization = gsp_gain_normalization + 0.01 * (gain_normalization - gsp_gain_normalization);
            gsp_out_l[t] = gsp_out_l[t] * gsp_gain_normalization;
            gsp_out_r[t] = gsp_out_r[t] * gsp_gain_normalization;
        }
    }
