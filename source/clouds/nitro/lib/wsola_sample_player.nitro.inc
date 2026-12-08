// clouds/dsp/correlator.{h,cc}, window.h, wsola_sample_player.h (Emilie Gillet, MIT): the
// pitch shifter / time stretcher mode (PLAYBACK_MODE_STRETCH). Two windows overlap-add the
// recording; each new window is aligned on the old one by a correlation of sign bits (32
// samples per XOR + popcount), the search spread over Prepare() calls.
//
// Reference build fixes (PLAN.md §5), reproduced here: Window::Start sets done_ = false (an
// upstream merge dropped it: stretch mode silent on master), and a shift by 32 in the
// correlator gives 0 (the module's ARM; x86 gives the word unchanged).
//
// The correlator's memory (3 blocks of kMaxWSOLASize / 32 + 2 words) is shared on the module
// with the pitch shifter's, which zeroes it at each Init / Clear: cr_clear() at the same
// places (gp_prepare), so stale words read at a search's end match.

    // ---------------------------------------------------------------- Correlator
    u32[390] cr_data;            // source = words 0..129, destination = words 130..389
    i32 cr_offset = 0;
    i32 cr_increment = 0;
    i32 cr_size = 0;
    i32 cr_candidate = 0;
    u32 cr_best_score = cast(0, u32);
    i32 cr_best_match = 0;
    bool cr_done = true;

    void cr_clear()
    {
        for (i32 i = 0; (i < 390); ++i) cr_data[i] = cast(0, u32);
    }

    void cr_init()
    {
        cr_offset = 0;
        cr_best_match = 0;
        cr_done = true;
    }

    i32 cr_best() { return cr_offset + ((cr_best_match * (cr_increment >> 4)) >> 12); }

    void cr_start_search(i32 size, i32 offset, i32 increment)
    {
        cr_offset = offset;
        cr_increment = increment;
        cr_best_score = cast(0, u32);
        cr_best_match = 0;
        cr_candidate = 0;
        cr_size = size;
        cr_done = false;
    }

    void cr_evaluate_next_candidate()
    {
        if (cr_done) return;
        i32 num_words = cr_size >> 5;
        i32 offset_words = cr_candidate >> 5;
        i32 offset_bits = cr_candidate & 31;
        u32 shift = cast(offset_bits, u32);
        u32 back = cast(32 - offset_bits, u32);
        u32 ones = cast(-1, u32);
        u32 m1 = cast(1431655765, u32);    // 0x55555555
        u32 m2 = cast(858993459, u32);     // 0x33333333
        u32 m4 = cast(252645135, u32);     // 0x0f0f0f0f
        u32 h01 = cast(16843009, u32);     // 0x01010101
        u32 xcorr = cast(0, u32);
        for (i32 i = 0; (i < num_words); ++i)
        {
            u32 source_bits = cr_data[i];
            u32 destination_bits = cr_data[130 + offset_words + i] << shift;
            if (offset_bits != 0) destination_bits = destination_bits | (cr_data[130 + offset_words + i + 1] >>> back);
            u32 count = (source_bits ^ destination_bits) ^ ones;
            count = count - ((count >>> cast(1, u32)) & m1);
            count = (count & m2) + ((count >>> cast(2, u32)) & m2);
            count = (((count + (count >>> cast(4, u32))) & m4) * h01) >>> cast(24, u32);
            xcorr = xcorr + count;
        }
        if (xcorr > cr_best_score)
        {
            cr_best_match = cr_candidate;
            cr_best_score = xcorr;
        }
        cr_candidate = cr_candidate + 1;
        cr_done = cr_candidate >= cr_size;
    }

    void cr_evaluate_some_candidates()
    {
        i32 num_candidates = (cr_size >> 2) + 16;
        while (num_candidates > 0)
        {
            cr_evaluate_next_candidate();
            num_candidates = num_candidates - 1;
        }
    }

    // ---------------------------------------------------------------- Window (two of them)
    i32[2] wn_first_sample;
    i32[2] wn_phase;
    i32[2] wn_phase_increment;
    f32[2] wn_envelope_phase_increment;
    bool[2] wn_done;
    bool[2] wn_half;
    bool[2] wn_regenerated;

    void wn_init(i32 k)
    {
        wn_done[k] = true;
        wn_regenerated[k] = false;
        wn_half[k] = false;
    }

    void wn_start(i32 k, i32 buffer_size, i32 start, i32 width, i32 phase_increment)
    {
        wn_first_sample[k] = (start + buffer_size) % buffer_size;
        wn_phase_increment[k] = phase_increment;
        wn_phase[k] = 0;
        wn_done[k] = false;          // restored (see the header)
        wn_regenerated[k] = false;
        wn_envelope_phase_increment[k] = 2.0 / cast(width, f32);
    }

    // OverlapAdd into ws_l / ws_r (the current frame)
    f32 ws_l = 0.0;
    f32 ws_r = 0.0;

    void wn_overlap_add(i32 k, i32 channels)
    {
        if (wn_done[k]) return;
        i32 phase_integral = wn_phase[k] >> 16;
        i32 phase_fractional = wn_phase[k] & 65535;
        i32 sample_index = wn_first_sample[k] + phase_integral;
        f32 envelope_phase = cast(phase_integral, f32) * wn_envelope_phase_increment[k];
        wn_done[k] = envelope_phase >= 2.0;
        wn_half[k] = envelope_phase >= 1.0;
        f32 gain = envelope_phase >= 1.0 ? 2.0 - envelope_phase : envelope_phase;
        f32 l = ab_read_hermite(0, sample_index, phase_fractional) * gain;
        if (channels == 1)
        {
            ws_l = ws_l + l;
            ws_r = ws_r + l;
        }
        else
        {
            f32 r = ab_read_hermite(1, sample_index, phase_fractional) * gain;
            ws_l = ws_l + l;
            ws_r = ws_r + r;
        }
        wn_phase[k] = wn_phase[k] + wn_phase_increment[k];
    }

    bool wn_needs_regeneration(i32 k) { return wn_half[k] && !wn_regenerated[k]; }

    // ---------------------------------------------------------------- WSOLASamplePlayer
    i32 ws_window_size = 2048;
    i32 ws_num_channels = 2;
    f32 ws_pitch = 0.0;
    f32 ws_smoothed_pitch = 0.0;
    f32 ws_position = 0.0;
    f32 ws_size_factor = 0.0;
    f32 ws_next_pitch_ratio = 1.0;
    bool ws_correlator_loaded = true;
    i32 ws_search_source = 0;
    i32 ws_search_target = 0;
    f32 ws_env_phase = 0.0;
    f32 ws_env_phase_increment = 0.5;
    i32 ws_elapsed = 0;
    f32[64] ws_out_l;
    f32[64] ws_out_r;

    void ws_init(i32 num_channels)
    {
        ws_num_channels = num_channels;
        ws_pitch = 0.0;
        ws_position = 0.0;
        ws_smoothed_pitch = 0.0;
        wn_init(0);
        wn_init(1);
        ws_next_pitch_ratio = 1.0;
        ws_correlator_loaded = true;
        ws_search_source = 0;
        ws_search_target = 0;
        ws_window_size = 2048;       // kMaxWSOLASize / 2
        ws_env_phase = 0.0;
        ws_env_phase_increment = 0.5;
        ws_elapsed = 0;
    }

    void ws_schedule_aligned_window(i32 k)
    {
        i32 next_window_position = cr_best();
        ws_correlator_loaded = false;
        wn_start(k, ab_size, next_window_position - (ws_window_size >> 1), ws_window_size,
                 cast(ws_next_pitch_ratio * 65536.0, i32));

        f32 pitch_error = ws_pitch - ws_smoothed_pitch;
        f32 pitch_error_sign = pitch_error < 0.0 ? -1.0 : 1.0;
        pitch_error = pitch_error * pitch_error_sign;
        if (pitch_error >= 12.0) pitch_error = 12.0;
        ws_smoothed_pitch = ws_smoothed_pitch + pitch_error * pitch_error_sign;
        f32 pitch_ratio = semitones_to_ratio(ws_smoothed_pitch);
        f32 inv_pitch_ratio = semitones_to_ratio(-ws_smoothed_pitch);
        ws_next_pitch_ratio = pitch_ratio;

        f32 size_factor = semitones_to_ratio((ws_size_factor - 1.0) * 60.0);
        i32 new_window_size = cast(size_factor * 4096.0, i32);
        i32 difference = new_window_size - ws_window_size;
        if (difference > 64 || difference < -64)
        {
            i32 error = difference >> 5;
            new_window_size = ws_window_size + error;
            ws_window_size = new_window_size - (new_window_size % 4);
        }

        // the centre of the window to mix in next
        i32 limit = ab_size;
        limit = limit - cast(2.0 * cast(ws_window_size, f32) * inv_pitch_ratio, i32);
        limit = limit - 2 * ws_window_size;
        if (limit < 0) limit = 0;
        i32 target_position = ab_head[0];
        target_position = target_position - cast(cast(limit, f32) * ws_position, i32);
        target_position = target_position - ws_window_size;

        ws_search_source = next_window_position;
        ws_search_target = target_position;
    }

    // ReadSignBits<num_channels>: the signs of `size` samples read from `source` at
    // phase_increment (16.16), packed 32 per word into cr_data from word `at`; returns the
    // number of whole words' samples (a multiple of 32)
    i32 ws_read_sign_bits(i32 channels, i32 phase_increment, i32 source_in, i32 size, i32 at)
    {
        i32 phase = 0;
        u32 bits = cast(0, u32);
        i32 bit_counter = 0;
        i32 num_samples = 0;
        i32 source = source_in;
        if (source < 0) source = source + ab_size;
        while ((phase >> 16) < size)
        {
            i32 integral = source + (phase >> 16);
            i32 fractional = phase & 65535;
            f32 s = ab_read_linear(0, integral, fractional);
            if (channels == 2) s = s + ab_read_linear(1, integral, fractional);
            if (s > 0.0) bits = bits | cast(1, u32);
            if ((bit_counter & 31) == 31)
            {
                cr_data[at + (bit_counter >> 5)] = bits;
                num_samples = num_samples + 32;
            }
            bit_counter = bit_counter + 1;
            bits = bits << cast(1, u32);
            phase = phase + phase_increment;
        }
        while ((bit_counter & 31) != 0)
        {
            if ((bit_counter & 31) == 31)
            {
                cr_data[at + (bit_counter >> 5)] = bits;
                num_samples = num_samples + 32;
            }
            bit_counter = bit_counter + 1;
            bits = bits << cast(1, u32);
        }
        return num_samples;
    }

    void ws_load_correlator()
    {
        if (ws_correlator_loaded) return;
        f32 stride = cast(ws_window_size, f32) / 2048.0;
        stride = constrain(stride, 1.0, 2.0);
        stride = stride * 65536.0;
        i32 increment = cast(stride * (ws_next_pitch_ratio < 1.25 ? 1.25 : ws_next_pitch_ratio), i32);
        i32 num_samples = ws_read_sign_bits(ws_num_channels, increment, ws_search_source, ws_window_size, 0);
        ws_read_sign_bits(ws_num_channels, increment, ws_search_target - ws_window_size, ws_window_size * 2, 130);
        cr_start_search(num_samples, ws_search_target - ws_window_size + (ws_window_size >> 1), increment);
        ws_correlator_loaded = true;
    }

    // Play(buffer, parameters, out, size) into ws_out_l / ws_out_r
    void ws_play(i32 size, f32 position, f32 size_param, f32 pitch, bool trigger)
    {
        ws_elapsed = ws_elapsed + 1;
        if (trigger)
        {
            ws_env_phase = 0.0;
            ws_env_phase_increment = 1.0 / cast(ws_elapsed, f32);
            ws_env_phase_increment = constrain(ws_env_phase_increment, 0.0001, 0.1);
            ws_elapsed = 0;
        }
        ws_env_phase = ws_env_phase + ws_env_phase_increment;
        if (ws_env_phase >= 1.0) ws_env_phase = 1.0;
        ws_position = position;
        ws_position = ws_position + (1.0 - ws_env_phase) * (1.0 - ws_position);
        ws_pitch = pitch;
        ws_size_factor = size_param;

        if (wn_done[0] && wn_done[1])
        {
            wn_regenerated[1] = true;
            ws_schedule_aligned_window(0);
        }
        for (i32 n = 0; (n < size); ++n)
        {
            ws_l = 0.0;
            ws_r = 0.0;
            wn_overlap_add(0, ws_num_channels);
            wn_overlap_add(1, ws_num_channels);
            for (i32 i = 0; (i < 2); ++i)
            {
                if (wn_needs_regeneration(i))
                {
                    wn_regenerated[i] = true;
                    ws_schedule_aligned_window(1 - i);
                    wn_overlap_add(1 - i, ws_num_channels);
                }
            }
            ws_out_l[n] = ws_l;
            ws_out_r[n] = ws_r;
        }
    }
