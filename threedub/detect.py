import logging
import socket
import time

"""
Implement network detection for the XYZ daVinci Mini w 3D Printer

Based on the on-the-wire data observed from XYZware
"""

log = logging.getLogger(__name__)

"""
Payload format is:
"OK"\n
IP Address\n
Port\n
Model\n
Firmware version\n
Serial Number\n
zeros
"""


def decode_payload(payload):
    parts = payload.split("\n")
    if parts[0] == "OK":
        return {
            "ip_address": parts[1],
            "tcp_port": parts[2],
            "model": parts[3],
            "firmware_version": parts[4],
            "serial_number": parts[5],
        }
    return False


def detect_mini_w():
    log.debug("Startig UDP discovery")
    send_port = 18500

    # We need to find a broadcast address
    broadcast = "192.168.2.255"
    payload = "XYZPRINTER"
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.setblocking(0)

    last_send_time = 0
    start_time = time.time()

    try:
        while True:
            now = time.time()
            if now - start_time > 30:
                raise Exception("Timeout. Unable to find daVinci Mini 1w")
            if now - last_send_time > 10:
                s.sendto(payload.encode(), (broadcast, send_port))
                last_send_time = now
                time.sleep(1)

            try:
                data, addr = s.recvfrom(1024)
                log.debug("received message: {}".format(data))
                r = decode_payload(data.decode("utf-8"))
                if r:
                    return r
            except:
                log.debug("No data, sleeping")
                time.sleep(1)
    finally:
        s.close()


"""
23:54:26.702556 IP dhcp163.burdekin.newbigin.49338 > 192.168.2.255.18500: UDP, length 10
        0x0000:  4500 0026 790f 0000 8011 3ac5 c0a8 02a3  E..&y.....:.....
        0x0010:  c0a8 02ff c0ba 4844 0012 d73e 5859 5a50  ......HD...>XYZP
        0x0020:  5249 4e54 4552                           RINTER
23:54:26.713696 IP davinci.burdekin.newbigin.18500 > dhcp163.burdekin.newbigin.49338: UDP, length 128
        0x0000:  4500 009c 038e 0000 4011 f0ba c0a8 0215  E.......@.......
        0x0010:  c0a8 02a3 4844 c0ba 0088 2952 4f4b 0a31  ....HD....)ROK.1
        0x0020:  3932 2e31 3638 2e32 2e32 310a 3931 3030  92.168.2.21.9100
        0x0030:  0a64 6156 696e 6369 204d 696e 6920 3177  .daVinci.Mini.1w
        0x0040:  200a 312e 322e 330a 3346 4d31 5750 4555  ..1.2.3.3FM1WPEU
        0x0050:  3443 4136 434e 3030 3443 0a00 0000 0000  4CA6CN004C......
        0x0060:  0000 0000 0000 0000 0000 0000 0000 0000  ................
        0x0070:  0000 0000 0000 0000 0000 0000 0000 0000  ................
        0x0080:  0000 0000 0000 0000 0000 0000 0000 0000  ................
        0x0090:  0000 0000 0000 0000 0000 0000            ............
"""
