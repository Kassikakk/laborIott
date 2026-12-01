# laborIott initial assessment

The adapter, instrument, virtual instrument (VInst), and procedure layers give laborIott a practical way to share device logic between local and remote deployments. VInst selects the local or ZeroMQ adapter from instrument configuration, while the ZeroMQ server exposes the underlying adapter on the equipment host. This structure accommodates vendor drivers on Windows and Linux and gives the project useful seams for hardware-free testing. The findings below can be addressed within the current architecture.

## Priorities

### 1. Secure the ZeroMQ boundary before expanding LAN use

The server binds to all interfaces and uses `recv_pyobj()`, which deserializes Python pickle before the request is checked. The client also unpickles replies. The server configures no authentication, and its interaction handler forwards requests directly to the configured adapter. This is especially consequential for SDK-backed servers because `SDKAdapter.interact()` evaluates command strings as Python. A reachable endpoint can expose the host process and connected equipment. See [ZMQServer.py](laborIott/server/ZMQServer.py#L26), [ZMQAdapter.py](laborIott/adapters/ZMQAdapter.py#L92), and [SDKAdapter.py](laborIott/adapters/SDKAdapter.py#L44).

Restrict existing endpoints to the intended hosts while migrating both sides together to a versioned, validated message format with explicit operations and structured errors. Authenticate peers and limit remote calls to supported device operations. Replace SDK expression evaluation with registered functions and typed arguments. Within the UI, replace the separate `exec()` dispatcher with an explicit mapping of supported command names to callables, preserving the existing argument conventions. See [visual.py](laborIott/visual.py#L79).

### 2. Bound connection attempts and handle uncertain device outcomes

The ZMQ client limits retries inside `send_recv()`, but `connect()` repeats its echo probe indefinitely. Instrument construction connects synchronously, so a missing server can stall window creation or a reconnect action. After a reply timeout, the client can resend the same operation even if the device already executed it. Socket replacement occurs outside the exchange lock, and disconnect reports success regardless of the reply. The server has no default error reply for unknown operations or exception handling around adapter dispatch, so a bad request or device error can interrupt service. See [ZMQAdapter.py](laborIott/adapters/ZMQAdapter.py#L41), [ZMQServer.py](laborIott/server/ZMQServer.py#L38), [instrument.py](laborIott/instruments/instrument.py#L3), and [VInst.py](laborIott/VInst/VInst.py#L74).

Use an overall connection deadline, keep blocking I/O off the Qt GUI thread, and give the socket a single owner with explicit shutdown. Retry only operations known to be safe to repeat or covered by request deduplication. Surface an unknown outcome to the operator when a state-changing command may have executed. Give the server predictable error replies and a clean stop path.

### 3. Make scan cancellation and failure converge on the same cleanup

The excitation procedure busy-waits for queues and instrument events. Its Stop handler cleans up and then calls an unbounded `join()` on the GUI thread. Window close waits up to ten seconds and then closes the instrument windows even if the worker has yet to exit. Normal worker completion schedules cleanup, but early returns and exceptions do not share that path. This makes operator-visible completion and the final device state dependent on how the scan ended. See [Excit.py](laborIott/procedures/Excit/Excit.py#L81), [scan waits and cleanup](laborIott/procedures/Excit/Excit.py#L285), and [window close](laborIott/procedures/Excit/Excit.py#L566).

Use cancellation-aware waits with deadlines and a single completion path for success, cancellation, and failure. Have the worker signal when it has stopped so the GUI can finish shutdown without blocking. Define the required cleanup for each participating device, including shutter state, and explicitly mark partial results.

### 4. Make installed workflows reproducible

A wheel built from a temporary source copy omitted `Source.ui`, `Excit.ini`, `ODcalib.txt`, and `MonoCal.conf`. The available source tree masks this problem because PyQt loads UI files from disk and the USBIO and Chirascan drivers read calibration data beside their Python modules. The wheel also included 17 modules under `Tests`. The Ruby procedure imports a `JYvon_VI` module absent from this tree, and its stage launcher points to a stage UI path absent from this tree. The README currently contains only the project heading. See [pyproject.toml](pyproject.toml), [visual.py](laborIott/visual.py#L35), [USBIO.py](laborIott/instruments/Inhouse/USBIO.py#L28), [Chirascan.py](laborIott/instruments/Chirascan/Chirascan.py#L23), [Ruby_proc.py](laborIott/procedures/JY_ruby/Ruby_proc.py#L13), and [Ruby_stage.py](laborIott/procedures/JY_ruby/Ruby_stage.py#L7).

Declare the runtime resources explicitly and verify them from an installed wheel. Establish which Ruby and other launchers are supported and fix their imports or document their external requirements. Document the supported device and OS combinations, launch commands, configuration locations, and required drivers. Move machine-specific values such as the Newport serial device path into configuration and put server startup behind explicit entry points. See [nwp842Server.py](laborIott/server/nwp842Server.py#L8).

### 5. Clarify adapter lifecycle and distinguish failed measurements

`Instrument.interact()` can return the caller's fallback when disconnected or when an exchange fails. Disconnect suppresses exceptions, so callers may have no indication that cleanup failed. `SDKAdapter.connect()` can report success on a platform for which it has no library-loading branch, and its disconnect path uses the Windows loader API even after Linux library loading. See [instrument.py](laborIott/instruments/instrument.py#L24) and [SDKAdapter.py](laborIott/adapters/SDKAdapter.py#L19).

Define connection, exchange failure, and cleanup semantics across adapters. Use explicit, repeatable shutdown and report failures with device and operation context. Review fallback values at measurement call sites so failed acquisitions cannot be recorded as valid samples. Verify SDK cleanup on each supported platform before standardizing it.

## Suggested first pass

Start with the remote endpoints in use and add a hardware-free regression suite alongside the transport changes. The existing Mock instrument and RNDAdapter give the suite a starting point. Use a deterministic fake for timeout, reconnect, single delivery of state-changing operations, and cleanup tests. Add an installed-wheel smoke check and an excitation cancellation test with fake instruments. Keep manual hardware scripts out of default test collection. Once those checks are in place, tackle the SDK lifecycle and supported entry points device by device.

## Verification and limits

Reviewed the repository instructions, packaging metadata, core layers, and representative drivers and procedures. All 66 Python files compiled in memory. The SDK adapter emitted an invalid escape sequence warning in its regular expression. Built and inspected the wheel in a temporary directory. This was an initial review without live hardware, GUI workflow execution, or network integration testing. Device behavior, calibration accuracy, and the behavior of deployed hosts remain unverified.
