// SPDX-License-Identifier: GPL-3.0-or-later

#include "GS/GSCapture.h"
#include "GS/GSXXH.h"
#include "GS/MultiISA.h"
#include "common/CrashHandler.h"
#include "kzgs_internal.h"
#include <csignal>

const ProcessorFeatures g_cpu{
    ProcessorFeatures::VectorISA::AVX2,
    __builtin_cpu_supports("fma") != 0,
    __builtin_cpu_supports("bmi2") != 0,
    true,
};

u64 (&MultiISAFunctions::GSXXH3_64_Long)(const void*, size_t) = MULTI_ISA_SELECT(GSXXH3_64_Long);
u32 (&MultiISAFunctions::GSXXH3_64_Update)(void*, const void*, size_t) = MULTI_ISA_SELECT(GSXXH3_64_Update);
u64 (&MultiISAFunctions::GSXXH3_64_Digest)(void*) = MULTI_ISA_SELECT(GSXXH3_64_Digest);

// Video recording and the D3D11 presentation hooks have no callers in the Linux launcher.
bool GSCapture::BeginCapture(float, GSVector2i, float, std::string) { return false; }
bool GSCapture::DeliverVideoFrame(GSTexture*) { return false; }
void GSCapture::EndCapture() {}
bool GSCapture::IsCapturing() { return false; }
bool GSCapture::IsCapturingVideo() { return false; }
bool GSCapture::IsCapturingAudio() { return false; }
TinyString GSCapture::GetElapsedTime() { return {}; }
GSVector2i GSCapture::GetSize() { return GSVector2i(0, 0); }
std::string GSCapture::GetNextCaptureFileName() { return {}; }
void GSCapture::Flush() {}

bool kzgs::PresentCapture(PresentSink) { return false; }
void kzgs::SmaaSetEnabled(bool) {}
void kzgs::SmaaInstall() {}

void CrashHandler::CrashSignalHandler(int signal, siginfo_t*, void*)
{
    std::signal(signal, SIG_DFL);
    std::raise(signal);
}
