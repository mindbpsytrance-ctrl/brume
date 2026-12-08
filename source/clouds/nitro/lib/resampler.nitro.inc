// Host rate <-> 32 kHz, stereo (our own code, not from Clouds): the Clouds core runs at the
// module's 32 kHz behind this. Windowed-sinc kernel rs_kernel (rs_kernel.nitro.inc, W = 40
// zero crossings at 32 kHz), evaluated at any fractional position (linear interpolation in a
// table of 256 points per sample). The positions are kept as exact integer fractions
// (n * fs / 32000), so nothing drifts.
//
// Down (host -> 32 kHz): rs_push(l, r) once per host frame; returns true when a 32 kHz frame
// is ready in rs_y_l / rs_y_r (at most one per host frame: every host rate is above 32 kHz).
// It is the input at 32 kHz time m, m * fs / 32000 host frames, available rs_kd host frames
// later. Up (32 kHz -> host): rs_write(l, r) appends a 32 kHz frame to the wet ring;
// rs_pull() once per host frame leaves in rs_o_l / rs_o_r the wet ring at 32 kHz time
// (n - rs_dry_delay) * 32000 / fs: the wet path is late by exactly rs_dry_delay host frames,
// = ceil(kRsLatency * fs / 32000) (about 3.75 ms; kRsLatency, in 32 kHz frames, covers both
// kernels and the processor's 32-frame blocks), and the dry path (rs_dry(), from the input
// ring) is delayed by the same whole number of host frames.

    const i32 kRsLatency = 120;   // >= 2 W + 33: see rs_pull
    i32 rs_fs = 48000;
    i32 rs_kd = 61;               // ceil(W * fs / 32000)
    f32 rs_ratio = 0.666666687;   // 32000 / fs
    i32 rs_dry_delay = 180;

    f32[1024] rd_l;
    f32[1024] rd_r;
    i32 rd_w = 0;
    i32 rd_lag = -1;    // newest host frame - centre of the next 32 kHz frame
    i32 rd_acc = 0;     // centre fraction, in 1 / 32000 of a host frame
    f32 rs_y_l = 0.0;
    f32 rs_y_r = 0.0;

    f32[512] rw_l;
    f32[512] rw_r;
    i32 rw_count = 0;
    i32 ru_i = 0;       // integer part of the 32 kHz read time
    i32 ru_acc = 0;     // fraction, in 1 / fs of a 32 kHz frame
    f32 rs_o_l = 0.0;
    f32 rs_o_r = 0.0;

    void rs_init(i32 fs)
    {
        rs_fs = fs;
        rs_kd = (kRsW * fs + 31999) / 32000;
        rs_ratio = 32000.0 / cast(fs, f32);
        rs_dry_delay = (kRsLatency * fs + 31999) / 32000;
        for (i32 i = 0; (i < 1024); ++i)
        {
            rd_l[i] = 0.0;
            rd_r[i] = 0.0;
        }
        for (i32 i = 0; (i < 512); ++i)
        {
            rw_l[i] = 0.0;
            rw_r[i] = 0.0;
        }
        rd_w = 0;
        rd_lag = -1;
        rd_acc = 0;
        rw_count = 0;
        // read time -rs_dry_delay * 32000 / fs = ru_i + ru_acc / fs, 0 <= ru_acc < fs
        i32 q = (rs_dry_delay * 32000 + fs - 1) / fs;
        ru_i = -q;
        ru_acc = q * fs - rs_dry_delay * 32000;
    }

    f32 rs_g(f32 u)
    {
        f32 a = fabs(u) * 256.0;
        i32 i = cast(a, i32);
        if (i >= 10240) return 0.0;
        f32 f = a - cast(i, f32);
        return rs_kernel[i] + (rs_kernel[i + 1] - rs_kernel[i]) * f;
    }

    bool rs_push(f32 l, f32 r)
    {
        rd_l[rd_w] = l;
        rd_r[rd_w] = r;
        rd_w = (rd_w + 1) & 1023;
        rd_lag = rd_lag + 1;
        if (rd_lag < rs_kd) return false;
        i32 centre = rd_w - 1 - rd_lag;
        f32 frac = cast(rd_acc, f32) / 32000.0;
        f32 y_l = 0.0;
        f32 y_r = 0.0;
        for (i32 j = 1 - rs_kd; (j <= rs_kd); ++j)
        {
            f32 h = rs_g((cast(j, f32) - frac) * rs_ratio);
            i32 k = (centre + j) & 1023;
            y_l = y_l + rd_l[k] * h;
            y_r = y_r + rd_r[k] * h;
        }
        rs_y_l = y_l * rs_ratio;
        rs_y_r = y_r * rs_ratio;
        rd_acc = rd_acc + rs_fs;
        i32 carry = rd_acc / 32000;
        rd_acc = rd_acc - carry * 32000;
        rd_lag = rd_lag - carry;
        return true;
    }

    void rs_write(f32 l, f32 r)
    {
        rw_l[rw_count & 511] = l;
        rw_r[rw_count & 511] = r;
        rw_count = rw_count + 1;
    }

    // Reads wet frames up to ru_i + W: already written since the delay is at least
    // kRsLatency >= 2 W + 33 32 kHz frames (the down kernel's W, a block of 32, rounding).
    void rs_pull()
    {
        f32 frac = cast(ru_acc, f32) / cast(rs_fs, f32);
        f32 y_l = 0.0;
        f32 y_r = 0.0;
        for (i32 j = 1 - kRsW; (j <= kRsW); ++j)
        {
            f32 h = rs_g(cast(j, f32) - frac);
            i32 k = (ru_i + j) & 511;
            y_l = y_l + rw_l[k] * h;
            y_r = y_r + rw_r[k] * h;
        }
        rs_o_l = y_l;
        rs_o_r = y_r;
        ru_acc = ru_acc + 32000;
        if (ru_acc >= rs_fs)
        {
            ru_acc = ru_acc - rs_fs;
            ru_i = ru_i + 1;
        }
    }

    // The input delayed by rs_dry_delay host frames (call after rs_push).
    f32 rs_dry(bool right)
    {
        i32 k = (rd_w - 1 - rs_dry_delay) & 1023;
        return right ? rd_r[k] : rd_l[k];
    }
