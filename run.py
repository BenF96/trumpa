import os
import sys
import logging
import platform

# Ensure PipeWire / PulseAudio / D-Bus runtime environment is set up for Linux system services
if platform.system() == "Linux":
    uid = os.getuid()
    runtime_dir = f"/run/user/{uid}"
    if os.path.exists(runtime_dir):
        os.environ['XDG_RUNTIME_DIR'] = runtime_dir
        pulse_socket = os.path.join(runtime_dir, 'pulse', 'native')
        if os.path.exists(pulse_socket):
            os.environ['PULSE_SERVER'] = f"unix:{pulse_socket}"
        pipewire_socket = os.path.join(runtime_dir, 'pipewire-0')
        if os.path.exists(pipewire_socket):
            os.environ['PIPEWIRE_RUNTIME_DIR'] = runtime_dir
        dbus_socket = os.path.join(runtime_dir, 'bus')
        if os.path.exists(dbus_socket):
            os.environ['DBUS_SESSION_BUS_ADDRESS'] = f"unix:path={dbus_socket}"

from app import create_app

logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] %(levelname)s in %(module)s: %(message)s'
)

app = create_app()

if __name__ == '__main__':
    host = os.environ.get('HOST', '0.0.0.0')
    port = int(os.environ.get('PORT', 5000))

    logging.info(f"Starting TRUMPA Offline PA Management Server on http://{host}:{port}")

    # HTTPS listener so phones and PCs can use their own microphone (browsers
    # only allow the microphone on https pages). HTTPS_PORT=0 turns it off.
    from app.https_server import start_https_server, https_port_from_env
    https_port = https_port_from_env()
    if start_https_server(app, host=host, port=https_port):
        app.config['HTTPS_PORT'] = https_port

    try:
        from waitress import serve
        serve(app, host=host, port=port, threads=6)
    except ImportError:
        app.run(host=host, port=port, debug=False)
