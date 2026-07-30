# ArduCopter SITL for DroneLens demos (native aarch64 build).
#
# Build (one-time, ~30-60 min on the Jetson):
#   cd /home/parasite/drone-lens
#   sudo docker build -f deploy/sitl.Dockerfile -t dronelens-sitl .
#   # (or, faster context: sudo docker build -t dronelens-sitl - < deploy/sitl.Dockerfile)
#
# Run (serves SITL on tcp:5760 via host networking so the backend's existing
# config.yaml — connection: "tcp:127.0.0.1:5760" — connects unchanged):
#   sudo systemctl stop mavlink-router          # free :5760 (no real FC in SITL)
#   sudo docker run --rm -it --network host dronelens-sitl
#   sudo systemctl restart dronelens            # AFTER SITL is up (no auto-reconnect)
#
# Optional MAVProxy console: drop --no-mavproxy below and append
#   "--out=udpout:127.0.0.1:14550", then set backend connection to
#   "udpin:0.0.0.0:14550" (MAVProxy owns 5760 in that mode).

FROM ubuntu:22.04

ENV DEBIAN_FRONTEND=noninteractive \
    TZ=UTC

RUN apt-get update && apt-get install -y --no-install-recommends \
        git sudo lsb-release tzdata ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Clone ArduPilot with submodules (SITL needs mavlink/waf/etc.).
RUN git clone --recurse-submodules https://github.com/ArduPilot/ardupilot /ardupilot

# install-prereqs-ubuntu.sh refuses to run as root and uses sudo internally,
# so build as a normal user with passwordless sudo.
RUN useradd -m -s /bin/bash ardu \
    && echo "ardu ALL=(ALL) NOPASSWD:ALL" > /etc/sudoers.d/ardu \
    && chmod 0440 /etc/sudoers.d/ardu \
    && chown -R ardu:ardu /ardupilot

USER ardu
ENV USER=ardu
WORKDIR /ardupilot

# Install build prerequisites, then build the SITL copter binary so the
# container starts fast at run time (sim_vehicle.py -N = no rebuild).
RUN Tools/environment_install/install-prereqs-ubuntu.sh -y
RUN ./waf configure --board sitl && ./waf copter

ENV PATH="/ardupilot/Tools/autotest:/home/ardu/.local/bin:${PATH}"

# Default home is CMAC (ArduPilot's default). Add --custom-location=lat,lon,alt,hdg
# to fly at a specific site.
ENTRYPOINT ["sim_vehicle.py", "-v", "ArduCopter", "--no-mavproxy", "-N"]
