#define WIN32_LEAN_AND_MEAN
#include <windows.h>

#include <cstdint>
#include <csignal>
#include <cstdio>
#include <cstdlib>
#include <exception>

namespace
{
void printStack()
{
    void *stack[40];
    HMODULE executable = GetModuleHandleW(nullptr);
    const auto base = reinterpret_cast<std::uintptr_t>(executable);
    const auto count = CaptureStackBackTrace(0, 40, stack, nullptr);
    std::fputs("[VPN3 exception] executable RVAs", stderr);
    for (unsigned i = 0; i < count; ++i)
    {
        HMODULE module = nullptr;
        if (GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                               reinterpret_cast<LPCSTR>(stack[i]), &module) && module == executable)
            std::fprintf(stderr, " %llx",
                         static_cast<unsigned long long>(reinterpret_cast<std::uintptr_t>(stack[i]) - base));
    }
    std::fputc('\n', stderr);
    std::fflush(stderr);
}

LONG CALLBACK traceCppException(EXCEPTION_POINTERS *exception)
{
    static unsigned reports = 0;
    if (exception->ExceptionRecord->ExceptionCode != 0xE06D7363u || reports >= 4u)
        return EXCEPTION_CONTINUE_SEARCH;
    ++reports;
    printStack();
    return EXCEPTION_CONTINUE_SEARCH;
}

struct InstallTrace
{
    InstallTrace()
    {
        if (std::getenv("VPN3_TRACE_EXCEPTION"))
        {
            AddVectoredExceptionHandler(1, traceCppException);
            std::signal(SIGABRT, [](int)
            {
                std::fputs("[VPN3 exception] abort\n", stderr);
                printStack();
                std::_Exit(3);
            });
            std::set_terminate([]
            {
                if (auto active = std::current_exception())
                {
                    try
                    {
                        std::rethrow_exception(active);
                    }
                    catch (const std::exception &error)
                    {
                        std::fprintf(stderr, "[VPN3 exception] terminate: %s\n", error.what());
                    }
                    catch (...)
                    {
                        std::fputs("[VPN3 exception] terminate from a guest transfer\n", stderr);
                    }
                }
                std::abort();
            });
        }
    }
} installTrace;
}
