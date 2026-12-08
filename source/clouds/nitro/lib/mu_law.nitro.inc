// clouds/dsp/mu_law.h (Emilie Gillet, MIT; the classic Sun g711 routine): int16 <-> 8-bit
// mu-law code. Codes are 0..255 (the module stores them in an int8 buffer: same byte).

    i32 lin2mulaw(i32 pcm_in)
    {
        i32 pcm_val = pcm_in >> 2;
        i32 mask = 255;
        if (pcm_val < 0)
        {
            pcm_val = -pcm_val;
            mask = 127;
        }
        if (pcm_val > 8159) pcm_val = 8159;
        pcm_val = pcm_val + 33;   // 0x84 >> 2
        i32 seg = 8;
        if (pcm_val <= 63) seg = 0;
        else if (pcm_val <= 127) seg = 1;
        else if (pcm_val <= 255) seg = 2;
        else if (pcm_val <= 511) seg = 3;
        else if (pcm_val <= 1023) seg = 4;
        else if (pcm_val <= 2047) seg = 5;
        else if (pcm_val <= 4095) seg = 6;
        else if (pcm_val <= 8191) seg = 7;
        if (seg >= 8) return 127 ^ mask;
        i32 uval = (seg << 4) | ((pcm_val >> (seg + 1)) & 15);
        return uval ^ mask;
    }
    i32 mulaw2lin(i32 u_val) { return cast(lut_ulaw[u_val & 255], i32); }
