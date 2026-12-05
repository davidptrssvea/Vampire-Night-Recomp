#include "vpn3_raw_mouse.h"

#define GLFW_INCLUDE_NONE
#define GLFW_EXPOSE_NATIVE_X11
#include <GLFW/glfw3.h>
#include <GLFW/glfw3native.h>
#include <X11/extensions/XInput2.h>

#include <algorithm>
#include <unordered_map>
#include <utility>

namespace vpn3
{
    struct RawMouse::State
    {
        struct Axis
        {
            int number = -1;
            double min = 0.0, max = 0.0;
            bool absolute = false;
        };

        struct Device
        {
            Axis x, y;
            Point last{};
            bool seenX = false, seenY = false;

            bool absolute() const { return x.absolute && y.absolute; }
            bool positioned() const { return seenX && seenY; }
        };

        struct Player
        {
            int device = 0;
            uint32_t presses = 0;
        };

        Display *display = nullptr;
        GLFWwindow *window = nullptr;
        Window root = 0;
        int screen = 0, opcode = 0;
        int preferredAbsolute = 0;
        bool twoGuns = false;
        LightGunSeats seats;
        std::array<Player, 2> players{};
        std::unordered_map<int, Device> devices;

        ~State() { if (display) XCloseDisplay(display); }

        void refreshDevices()
        {
            int count = 0;
            XIDeviceInfo *list = XIQueryDevice(display, XIAllDevices, &count);
            if (!list)
                return;
            std::unordered_map<int, Device> active;
            for (int i = 0; i < count; ++i)
            {
                const auto &info = list[i];
                if (!info.enabled || (info.use != XISlavePointer && info.use != XIFloatingSlave))
                    continue;
                Device device;
                bool buttons = false;
                for (int j = 0; j < info.num_classes; ++j)
                {
                    const auto *cls = info.classes[j];
                    buttons |= cls->type == XIButtonClass;
                    if (cls->type != XIValuatorClass)
                        continue;
                    const auto &axis = *reinterpret_cast<const XIValuatorClassInfo *>(cls);
                    const Axis value{axis.number, axis.min, axis.max, axis.mode == XIModeAbsolute && axis.max > axis.min};
                    if (axis.number == 0)
                        device.x = value;
                    if (axis.number == 1)
                        device.y = value;
                }
                if (!buttons || device.x.number < 0 || device.y.number < 0)
                    continue;
                if (auto old = devices.find(info.deviceid); old != devices.end())
                {
                    device.last = old->second.last;
                    device.seenX = old->second.seenX;
                    device.seenY = old->second.seenY;
                }
                active.emplace(info.deviceid, device);
            }
            XIFreeDeviceInfo(list);
            for (const auto &[id, _] : devices)
            {
                if (active.contains(id))
                    continue;
                const int seat = seats.remove(id);
                if (seat >= 0)
                    players[seat] = {};
                else if (players[0].device == id)
                    players[0] = {};
                if (preferredAbsolute == id)
                    preferredAbsolute = 0;
            }
            devices.swap(active);
        }

        void read(const XIRawEvent &event)
        {
            const int id = event.sourceid;
            const auto found = devices.find(id);
            if (found == devices.end())
                return;
            auto &device = found->second;
            const bool absolute = device.absolute();
            if ((twoGuns && !absolute) || (!twoGuns && preferredAbsolute && preferredAbsolute != id))
                return;

            if (!absolute && !device.positioned())
            {
                glfwGetCursorPos(window, &device.last.x, &device.last.y);
                device.seenX = device.seenY = true;
            }
            const double *value = event.raw_values;
            int width = 0, height = 0;
            if (!absolute && event.evtype == XI_RawMotion)
                glfwGetWindowSize(window, &width, &height);
            for (int index = 0; value && index < 8 * event.valuators.mask_len; ++index)
            {
                if (!XIMaskIsSet(event.valuators.mask, index))
                    continue;
                const double sample = *value++;
                const auto move = [&](const Axis &axis, double &position, bool &seen, int extent) {
                    if (axis.number != index)
                        return;
                    if (absolute)
                        position = std::clamp((sample - axis.min) / (axis.max - axis.min), 0.0, 1.0);
                    else if (extent > 0)
                        position = std::clamp(position + sample, 0.0, static_cast<double>(extent - 1));
                    seen = true;
                };
                move(device.x, device.last.x, device.seenX, width);
                move(device.y, device.last.y, device.seenY, height);
            }
            const bool press = event.evtype == XI_RawButtonPress;
            int seat = 0;
            if (twoGuns)
            {
                const auto assignment = seats.route(id, device.positioned(), press && event.detail == 1);
                seat = assignment.seat;
                if (seat < 0)
                    return;
                players[seat].device = id;
                if (assignment.joined)
                    return;
            }
            else if (device.positioned())
            {
                players[0].device = id;
                if (absolute)
                    preferredAbsolute = id;
            }
            if (press)
            {
                // X11 left, middle, right and side buttons. Wheel events use buttons 4–7.
                constexpr std::array bits{0u, 1u, 4u, 2u, 0u, 0u, 0u, 0u, 8u, 16u};
                if (event.detail > 0 && event.detail < static_cast<int>(bits.size()))
                    players[seat].presses |= bits[event.detail];
            }
        }
    };

    RawMouse::RawMouse() = default;
    RawMouse::~RawMouse() = default;

    bool RawMouse::attach(void *window)
    {
        if (!window || state_)
            return false;
        auto state = std::make_unique<State>();
        state->window = static_cast<GLFWwindow *>(window);
        state->display = XOpenDisplay(nullptr);
        if (!state->display)
            return false;
        int event = 0, error = 0, major = 2, minor = 1;
        if (!XQueryExtension(state->display, "XInputExtension", &state->opcode, &event, &error) ||
            XIQueryVersion(state->display, &major, &minor) != Success || (major == 2 && minor < 1))
            return false;
        XWindowAttributes attributes{};
        if (!XGetWindowAttributes(state->display, glfwGetX11Window(state->window), &attributes))
            return false;
        state->root = attributes.root;
        state->screen = XScreenNumberOfScreen(attributes.screen);
        std::array<unsigned char, XIMaskLen(XI_LASTEVENT)> raw{};
        XISetMask(raw.data(), XI_RawMotion);
        XISetMask(raw.data(), XI_RawButtonPress);
        std::array<unsigned char, XIMaskLen(XI_LASTEVENT)> changes{};
        XISetMask(changes.data(), XI_HierarchyChanged);
        XISetMask(changes.data(), XI_DeviceChanged);
        XIEventMask masks[] = {{XIAllMasterDevices, static_cast<int>(raw.size()), raw.data()},
                               {XIAllDevices, static_cast<int>(changes.size()), changes.data()}};
        if (XISelectEvents(state->display, state->root, masks, 2) != Success)
            return false;
        state->refreshDevices();
        state_ = std::move(state);
        return true;
    }

    void RawMouse::poll(bool focused)
    {
        if (!state_)
            return;
        if (!focused)
        {
            state_->preferredAbsolute = 0;
            for (auto &[id, device] : state_->devices)
                device.seenX = device.seenY = false;
            for (auto &player : state_->players)
                player.presses = 0;
        }
        while (XPending(state_->display))
        {
            XEvent event{};
            XNextEvent(state_->display, &event);
            auto &cookie = event.xcookie;
            if (event.type != GenericEvent || cookie.extension != state_->opcode ||
                !XGetEventData(state_->display, &cookie))
                continue;
            if (cookie.evtype == XI_HierarchyChanged || cookie.evtype == XI_DeviceChanged)
                state_->refreshDevices();
            else if (focused && (cookie.evtype == XI_RawMotion || cookie.evtype == XI_RawButtonPress))
                state_->read(*static_cast<const XIRawEvent *>(cookie.data));
            XFreeEventData(state_->display, &cookie);
        }
    }

    void RawMouse::setTwoGuns(bool enabled)
    {
        if (state_ && state_->twoGuns != enabled)
        {
            state_->twoGuns = enabled;
            state_->players = {};
            state_->seats = {};
            state_->preferredAbsolute = 0;
        }
    }

    int RawMouse::waitingForGun() const
    {
        return state_ && state_->twoGuns ? state_->seats.waitingFor() : 0;
    }

    bool RawMouse::hasPosition(int seat) const
    {
        if (!state_)
            return false;
        const auto device = state_->devices.find(state_->players[seat].device);
        return device != state_->devices.end() && device->second.positioned();
    }

    Point RawMouse::position(Point fallback, double width, double height, int seat) const
    {
        if (!hasPosition(seat) || width <= 0.0 || height <= 0.0)
            return fallback;
        const auto &device = state_->devices.at(state_->players[seat].device);
        if (!device.absolute())
            return device.last;
        int x = 0, y = 0;
        glfwGetWindowPos(state_->window, &x, &y);
        return {device.last.x * (DisplayWidth(state_->display, state_->screen) - 1) - x,
                device.last.y * (DisplayHeight(state_->display, state_->screen) - 1) - y};
    }

    uint32_t RawMouse::takePresses(int seat) const
    {
        return state_ ? std::exchange(state_->players[seat].presses, 0u) : 0;
    }
}
