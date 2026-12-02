"""Time fresh Newport 1830 readings over USB using the Read Done bit."""

import argparse
import math
import statistics
import sys
import time

from laborIott.adapters.SDKAdapter import SDKAdapter


READ_DONE = 0x80
BUFFER_SIZE = 128


def sdk_call(adapter, command):
    result = adapter.interact(command)
    if not result or result[0] < 0:
        raise RuntimeError(f"USB SDK call failed: {command}, result={result!r}")
    return result


def send(adapter, device_id, command):
    wire = command + b"\n"
    sdk_call(
        adapter,
        f"newp_usb_send_ascii({device_id}, c_char_p({wire!r}), c_ulong({len(wire)}))",
    )


def query(adapter, device_id, command):
    send(adapter, device_id, command)
    _, buffer, length = sdk_call(
        adapter,
        f"newp_usb_get_ascii({device_id}, byref(c_char*{BUFFER_SIZE}), "
        f"{BUFFER_SIZE}, byref(c_ulong))",
    )
    if not 0 < length <= BUFFER_SIZE:
        raise RuntimeError(f"{command!r} returned an invalid response length: {length}")
    return b"".join(buffer[:length]).rstrip(b"\x00").strip()


def measure(ask, count, poll_interval, timeout):
    samples = []
    for index in range(1, count + 1):
        started = time.perf_counter()
        deadline = started + timeout
        polls = 0
        status = None
        while time.perf_counter() < deadline:
            response = ask(b"Q?")
            polls += 1
            try:
                status = int(response)
            except ValueError as exc:
                raise RuntimeError(f"Q? returned {response!r}, expected a status byte") from exc
            if not 0 <= status <= 255:
                raise RuntimeError(f"Q? returned an out-of-range status byte: {status}")
            ready_at = time.perf_counter()
            if status & READ_DONE and ready_at <= deadline:
                break
            remaining = deadline - ready_at
            if remaining > 0:
                time.sleep(min(poll_interval, remaining))
        else:
            raise TimeoutError(
                f"Sample {index}: Read Done timed out after {polls} polls "
                f"(last status: {status})"
            )

        response = ask(b"D?")
        finished = time.perf_counter()
        try:
            reading = float(response)
        except ValueError as exc:
            raise RuntimeError(f"D? returned {response!r}, expected a numeric reading") from exc
        if not math.isfinite(reading):
            raise RuntimeError(f"D? returned a non-finite reading: {response!r}")

        samples.append((response.decode("ascii"), status, polls, ready_at - started,
                        finished - ready_at, finished - started))
    return samples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=20, help="number of readings")
    parser.add_argument("--poll-ms", type=float, default=10, help="delay between status polls")
    parser.add_argument("--timeout", type=float, default=2, help="seconds to wait per reading")
    parser.add_argument("--dll", default="usbdll", help="SDK library name or path")
    args = parser.parse_args()
    if args.count < 1:
        parser.error("--count must be at least 1")
    for name, value in (("--poll-ms", args.poll_ms), ("--timeout", args.timeout)):
        if not math.isfinite(value) or value <= 0:
            parser.error(f"{name} must be finite and positive")

    adapter = SDKAdapter(args.dll, use_cdll=False)
    try:
        if not adapter.connect() or adapter.conn is None:
            raise RuntimeError(f"Could not load {args.dll!r}")
        try:
            sdk_call(adapter, "newp_usb_init_system()")
            try:
                sdk_call(adapter, "newp_usb_init_product(0xCEC7)")
                _, buffer = sdk_call(
                    adapter, f"newp_usb_get_device_info(byref(c_char*{BUFFER_SIZE}))"
                )
                info = b"".join(buffer).split(b"\x00", 1)[0]
                device_id, separator, _ = info.partition(b",")
                if not separator or not device_id.strip().isdigit():
                    raise RuntimeError(f"No Newport device ID found in {info!r}")
                device_id = int(device_id)
                send(adapter, device_id, b"C")
                samples = measure(
                    lambda command: query(adapter, device_id, command),
                    args.count, args.poll_ms / 1000, args.timeout,
                )
            finally:
                sdk_call(adapter, "newp_usb_uninit_system()")
        finally:
            adapter.disconnect()
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, AttributeError) as exc:
        print(f"Newport timing test: {exc}", file=sys.stderr)
        return 1

    print("Sample    D? response  Status  Polls  Ready ms     D? ms  Cycle ms")
    for index, (reading, status, polls, wait, read, cycle) in enumerate(samples, 1):
        print(f"{index:6}  {reading:>13}  0x{status:02X}  {polls:6}  "
              f"{wait * 1000:8.2f}  {read * 1000:8.2f}  {cycle * 1000:8.2f}")
    cycles = [sample[-1] for sample in samples]
    elapsed = sum(cycles)
    print(f"{len(samples)} readings in {elapsed:.3f} s of measured cycles "
          f"({len(samples) / elapsed:.2f} readings/s)")
    print(f"Cycle min/mean/max: {min(cycles) * 1000:.2f}/"
          f"{statistics.mean(cycles) * 1000:.2f}/{max(cycles) * 1000:.2f} ms")
    return 0


if __name__ == "__main__":
    sys.exit(main())
