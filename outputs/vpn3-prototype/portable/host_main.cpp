#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#else
#include <dlfcn.h>
#endif
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <stdexcept>

#include "ps2_runtime.h"
#include "ps2_stubs.h"
#include "ps2_syscalls.h"
#include "runtime/ee_scheduler.h"
#include "guest_api.h"

extern const uint32_t g_ps2RecompiledFunctionTableBase = 0x00140000u;
extern const uint32_t g_ps2RecompiledFunctionTableEnd = 0x00840000u;
extern const uint32_t g_ps2RecompiledFunctionTableSlotCount =
    (g_ps2RecompiledFunctionTableEnd - g_ps2RecompiledFunctionTableBase) / 4u;
GuestFunction g_ps2RecompiledFunctionTable[g_ps2RecompiledFunctionTableSlotCount]{};

static const Vpn3GuestApi guestApi{
    vpn3GuestApiVersion, sizeof(R5900Context), offsetof(R5900Context, pc), offsetof(R5900Context, f),
    [](PS2Runtime *runtime, uint8_t *ram, R5900Context *ctx, uint32_t target, uint32_t source,
       uint32_t next, int kind, const char *label) {
        return runtime->dispatchGuestBranch(ram, ctx, target, source, next,
                                            static_cast<PS2Runtime::GuestBranchKind>(kind), label);
    },
    [](PS2Runtime *runtime, uint32_t cycles) noexcept { return runtime->eeCheckpointDue(cycles); },
    [](PS2Runtime *runtime, size_t index, uint32_t ticks) noexcept {
        return runtime->eeScheduler().checkpointIdleTimer(index, ticks);
    },
    [](PS2Runtime *runtime, uint32_t ticks, uint32_t pc) { runtime->eeWaitVSyncTicks(ticks, pc); },
    [](PS2Runtime *runtime, R5900Context *ctx, int exception) {
        runtime->SignalException(ctx, static_cast<PS2Exception>(exception));
    },
    [](PS2Runtime *runtime, R5900Context *ctx) { runtime->clearLLBit(ctx); },
    [](PS2Runtime *runtime, uint8_t *ram, R5900Context *ctx, uint32_t code) {
        runtime->handleSyscall(ram, ctx, code);
    },
    [](PS2Runtime *runtime, uint8_t *ram, R5900Context *ctx, uint32_t address) {
        runtime->executeVU0Microprogram(ram, ctx, address);
    },
    [](PS2Runtime *runtime, uint8_t *ram, R5900Context *ctx, uint32_t address) {
        runtime->vu0StartMicroProgram(ram, ctx, address);
    },
    [](PS2Runtime *runtime, uint8_t *ram, R5900Context *ctx, uint32_t address, void *target) {
        const auto value = runtime->Load128(ram, ctx, address);
        std::memcpy(target, &value, sizeof(value));
    },
    [](PS2Runtime *runtime, uint8_t *ram, R5900Context *ctx, uint32_t address, const void *source) {
        __m128i value;
        std::memcpy(&value, source, sizeof(value));
        runtime->Store128(ram, ctx, address, value);
    },
    [](const char *message) { throw std::runtime_error(message); },
#define VPN3_ACCESS(bits, type) \
    [](PS2Runtime *r, uint8_t *ram, R5900Context *c, uint32_t a) { return r->Load##bits(ram, c, a); }, \
    [](PS2Runtime *r, uint8_t *ram, R5900Context *c, uint32_t a, type v) { r->Store##bits(ram, c, a, v); },
    VPN3_SCALAR_ACCESS(VPN3_ACCESS)
#undef VPN3_ACCESS
#define VPN3_OP(name) [](PS2Runtime *r, uint8_t *ram, R5900Context *c) { r->name(ram, c); },
    VPN3_EE_OPERATIONS(VPN3_OP)
#undef VPN3_OP
#define VPN3_STUB(name) ps2_stubs::name,
    VPN3_GUEST_STUB_LIST(VPN3_STUB)
#undef VPN3_STUB
#define VPN3_SYSCALL(name) ps2_syscalls::name,
    VPN3_GUEST_SYSCALL_LIST(VPN3_SYSCALL)
#undef VPN3_SYSCALL
};

int vpn3RuntimeMain(int argc, char *argv[]);

int main(int argc, char **argv)
{
#ifdef _WIN32
    const auto modulePath = std::filesystem::current_path() / L"vpn3-guest.dll";
    const HMODULE module = LoadLibraryExW(modulePath.c_str(), nullptr,
                                         LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    if (!module)
    {
        std::fprintf(stderr, "Could not load the locally compiled guest (Win32 %lu).\n", GetLastError());
        return 2;
    }
    const FARPROC entry = GetProcAddress(module, "vpn3AttachGuest");
#else
    const auto modulePath = std::filesystem::current_path() / "vpn3-guest.so";
    void *module = dlopen(modulePath.c_str(), RTLD_NOW | RTLD_LOCAL);
    if (!module)
    {
        std::fprintf(stderr, "Could not load the locally compiled guest: %s\n", dlerror());
        return 2;
    }
    const auto entry = dlsym(module, "vpn3AttachGuest");
#endif
    const auto attach = reinterpret_cast<Vpn3AttachGuest>(entry);
    Vpn3GuestTable table{};
    if (!attach || !attach(&guestApi, &table) || !table.functions || table.base % 4u ||
        table.base < g_ps2RecompiledFunctionTableBase || table.end > g_ps2RecompiledFunctionTableEnd ||
        table.end <= table.base || (table.end - table.base) / 4u != table.count)
    {
        std::fputs("The guest module does not match this runtime.\n", stderr);
        return 3;
    }
    const size_t offset = (table.base - g_ps2RecompiledFunctionTableBase) / 4u;
    std::memcpy(g_ps2RecompiledFunctionTable + offset, table.functions, table.count * sizeof(GuestFunction));
    std::fprintf(stderr, "Loaded local guest module (%u address slots).\n", table.count);
    return vpn3RuntimeMain(argc, argv);
}
