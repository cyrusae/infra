# Blender, for Dot's render pod (../blender.yaml). Built by hand: README.md, "Blender".
# server.py and run_scene.py aren't in here. They're mounted, so only a new Blender
# means a new image.
#
# bpy is Blender as a Python module, from the Blender Foundation. Each bpy works with
# one Python version only, so change both together. 5.2 is a long-term release,
# supported until July 2028.
FROM python:3.13-slim
RUN apt-get update \
 && apt-get install -y --no-install-recommends tini libegl1 libgl1 \
    libgomp1 libice6 libsm6 libx11-6 libxfixes3 libxi6 libxkbcommon0 libxrender1 \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir bpy==5.2.6 \
 && python -c "import bpy; print(bpy.app.version_string)"
RUN useradd --uid 1000 --create-home blender
USER blender
ENTRYPOINT ["tini", "-g", "--"]
CMD ["python", "/app/server.py"]
