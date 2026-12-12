"""
Network addresses a PC on the same network can use to open TRUMPA.

Shown on the Settings page. Addresses are looked up on every request, since a
Wi-Fi hotspot or router may hand the device a different address after a reboot.
"""
import psutil
import socket

# Interfaces that never lead to another computer on the local network
_SKIP_PREFIXES = ('lo', 'docker', 'br-', 'veth', 'virbr', 'vmnet', 'vboxnet', 'tun', 'tap', 'wg')


def _interface_label(name):
    n = name.lower()
    if n.startswith(('wlan', 'wl', 'wi-fi', 'wifi')):
        return 'Wi-Fi'
    if n.startswith(('eth', 'en', 'ethernet')):
        return 'Ethernet'
    if n.startswith(('usb', 'rndis')):
        return 'USB network'
    return name


def get_access_urls(port, https_port=None):
    """[{'interface': 'Wi-Fi', 'ip': '10.195.68.185', 'url': 'http://10.195.68.185:5000',
         'https_url': 'https://10.195.68.185:5443' or None}, ...]"""
    found = []
    try:
        addrs = psutil.net_if_addrs()
        stats = psutil.net_if_stats()
    except Exception:
        return found
    for name, entries in addrs.items():
        if name.lower().startswith(_SKIP_PREFIXES):
            continue
        if name in stats and not stats[name].isup:
            continue
        for a in entries:
            if a.family != socket.AF_INET:
                continue
            ip = a.address
            if ip.startswith('127.') or ip.startswith('169.254.'):
                continue
            found.append({
                'interface': _interface_label(name),
                'ip': ip,
                'url': f'http://{ip}:{port}',
                'https_url': f'https://{ip}:{https_port}' if https_port else None,
            })
    # Wired first, then Wi-Fi, then anything else
    order = {'Ethernet': 0, 'Wi-Fi': 1}
    found.sort(key=lambda d: (order.get(d['interface'], 2), d['ip']))
    return found
