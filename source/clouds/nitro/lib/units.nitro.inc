// stmlib/dsp/units.h (Emilie Gillet, MIT)

    f32 semitones_to_ratio(f32 semitones)
    {
        f32 pitch = semitones + 128.0;
        i32 pitch_integral = cast(pitch, i32);
        f32 pitch_fractional = pitch - cast(pitch_integral, f32);
        return lut_pitch_ratio_high[pitch_integral] * lut_pitch_ratio_low[cast(pitch_fractional * 256.0, i32)];
    }
