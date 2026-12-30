import * as THREE from "./vendor/three.bundle.js";

const PART = 0xf0b323;
const PLATE = 0x2f3a45;
const GRID = 0x56636f;
const GRID_STRONG = 0x8896a3;
const DIMENSION = 0x4a9fe0;
const MAX_TRIANGLES_FOR_EDGES = 150000;

/** Shows one part on the printer's bed, with its measured size drawn around it. */
export class PartViewer {
    constructor(container) {
        this.container = container;
        this.renderer = new THREE.WebGLRenderer({antialias: true, alpha: true});
        this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
        this.renderer.domElement.setAttribute("aria-hidden", "true");
        container.appendChild(this.renderer.domElement);

        this.scene = new THREE.Scene();
        this.camera = new THREE.PerspectiveCamera(35, 1, 0.1, 10000);
        this.camera.up.set(0, 0, 1);

        this.scene.add(new THREE.HemisphereLight(0xffffff, 0x7d8a96, 1.6));
        const key = new THREE.DirectionalLight(0xffffff, 2.2);
        key.position.set(-1, -1.6, 2.4);
        const fill = new THREE.DirectionalLight(0xffffff, 0.7);
        fill.position.set(2, 1, 0.6);
        this.scene.add(key, fill);

        this.bedGroup = new THREE.Group();
        this.partGroup = new THREE.Group();
        this.scene.add(this.bedGroup, this.partGroup);

        this.labels = [0, 1, 2].map(() => {
            const label = document.createElement("span");
            label.className = "aip-dimension";
            label.hidden = true;
            container.appendChild(label);
            return {element: label, position: new THREE.Vector3()};
        });

        this.controls = new THREE.OrbitControls(this.camera, this.renderer.domElement);
        this.controls.maxPolarAngle = Math.PI * 0.95;
        this.controls.addEventListener("change", () => this.render());

        this.box = null;
        this.bedKey = "";
        this.setBed({x: 200, y: 200, z: 200});
        this.resetView();

        // The tab has no size while it is hidden, so this also handles showing it.
        this.resizeObserver = new ResizeObserver(() => this.resize());
        this.resizeObserver.observe(container);
    }

    setBed(bed) {
        const key = JSON.stringify(bed);
        if (key === this.bedKey) return;
        this.bedKey = key;
        this.bed = bed;
        clear(this.bedGroup);

        const thickness = 2;
        const material = new THREE.MeshStandardMaterial({color: PLATE, roughness: 0.9});
        let plate;
        if (bed.round) {
            plate = new THREE.Mesh(
                new THREE.CylinderGeometry(bed.x / 2, bed.x / 2, thickness, 96),
                material
            );
            plate.rotation.x = Math.PI / 2;
        } else {
            plate = new THREE.Mesh(new THREE.BoxGeometry(bed.x, bed.y, thickness), material);
        }
        plate.position.z = -thickness / 2 - 0.15;
        this.bedGroup.add(plate);

        // One line per centimetre, a stronger one every five.
        const fine = [];
        const strong = [];
        const halfX = bed.x / 2;
        const halfY = bed.y / 2;
        const add = (index, ...points) => (index % 5 === 0 ? strong : fine).push(...points);
        for (let i = -Math.floor(halfX / 10); i <= halfX / 10; i++) {
            const x = i * 10;
            const y = bed.round ? Math.sqrt(Math.max(0, halfX * halfX - x * x)) : halfY;
            add(i, x, -y, 0, x, y, 0);
        }
        for (let i = -Math.floor(halfY / 10); i <= halfY / 10; i++) {
            const y = i * 10;
            const x = bed.round ? Math.sqrt(Math.max(0, halfX * halfX - y * y)) : halfX;
            add(i, -x, y, 0, x, y, 0);
        }
        this.bedGroup.add(lines(fine, GRID, 0.7), lines(strong, GRID_STRONG, 0.9));
    }

    /** Shows an STL given as an ArrayBuffer. */
    show(data, bed, keepView) {
        const geometry = new THREE.STLLoader().parse(data);
        geometry.computeBoundingBox();
        const center = geometry.boundingBox.getCenter(new THREE.Vector3());
        geometry.translate(-center.x, -center.y, 0);
        geometry.computeBoundingBox();

        this.setBed(bed);
        this.clearPart();
        this.partGroup.add(
            new THREE.Mesh(
                geometry,
                new THREE.MeshStandardMaterial({
                    color: PART,
                    roughness: 0.55,
                    side: THREE.DoubleSide,
                    polygonOffset: true,
                    polygonOffsetFactor: 1,
                    polygonOffsetUnits: 1
                })
            )
        );
        if (geometry.attributes.position.count / 3 <= MAX_TRIANGLES_FOR_EDGES) {
            this.partGroup.add(
                new THREE.LineSegments(
                    new THREE.EdgesGeometry(geometry, 28),
                    new THREE.LineBasicMaterial({color: 0x6b4a00, transparent: true, opacity: 0.55})
                )
            );
        }
        this.box = geometry.boundingBox.clone();
        this.addDimensions();
        // Keep the angle between versions, unless the part no longer suits the zoom.
        const growth = this.box.getBoundingSphere(new THREE.Sphere()).radius / this.framedRadius;
        if (keepView && growth > 0.75 && growth < 1.25) this.render();
        else this.resetView();
    }

    clearPart() {
        clear(this.partGroup);
        this.box = null;
        this.labels.forEach((label) => (label.element.hidden = true));
        this.render();
    }

    addDimensions() {
        const {min, max} = this.box;
        const size = this.box.getSize(new THREE.Vector3());
        const gap = Math.max(4, Math.max(size.x, size.y, size.z) * 0.09);
        const tick = gap * 0.35;
        const y = min.y - gap;
        const x = max.x + gap;
        const points = [
            // width, along the front
            min.x, y, min.z, max.x, y, min.z,
            min.x, y - tick, min.z, min.x, y + tick, min.z,
            max.x, y - tick, min.z, max.x, y + tick, min.z,
            // depth, along the right side
            x, min.y, min.z, x, max.y, min.z,
            x - tick, min.y, min.z, x + tick, min.y, min.z,
            x - tick, max.y, min.z, x + tick, max.y, min.z,
            // height, at the back right corner so that it stays beside the part
            x, max.y, min.z, x, max.y, max.z,
            x - tick, max.y, max.z, x + tick, max.y, max.z
        ];
        this.partGroup.add(lines(points, DIMENSION, 1));
        this.labels[0].position.set((min.x + max.x) / 2, y, min.z);
        this.labels[1].position.set(x, (min.y + max.y) / 2, min.z);
        this.labels[2].position.set(x, max.y, (min.z + max.z) / 2);
        [size.x, size.y, size.z].forEach((value, i) => {
            this.labels[i].element.textContent = `${Number(value.toFixed(1))} mm`;
            this.labels[i].element.hidden = false;
        });
    }

    resetView() {
        const target = new THREE.Vector3();
        let radius = Math.hypot(this.bed.x, this.bed.y) * 0.42;
        if (this.box) {
            const sphere = this.box.getBoundingSphere(new THREE.Sphere());
            target.copy(sphere.center);
            radius = sphere.radius * 1.45;
            this.framedRadius = sphere.radius;
        }
        const halfAngle = THREE.MathUtils.degToRad(this.camera.fov / 2);
        const narrow = Math.min(1, this.camera.aspect);
        const distance = radius / Math.sin(halfAngle) / narrow;
        const direction = new THREE.Vector3(0.75, -1.15, 0.8).normalize();
        this.controls.target.copy(target);
        this.camera.position.copy(target).addScaledVector(direction, distance);
        this.camera.near = Math.max(0.1, distance / 200);
        this.camera.far = distance * 20 + 2000;
        this.camera.updateProjectionMatrix();
        this.controls.update();
        this.render();
    }

    resize() {
        const {clientWidth: width, clientHeight: height} = this.container;
        if (!width || !height) return;
        const wasHidden = !this.sized;
        this.sized = true;
        this.renderer.setSize(width, height, false);
        this.camera.aspect = width / height;
        this.camera.updateProjectionMatrix();
        if (wasHidden) this.resetView();
        else this.render();
    }

    render() {
        this.renderer.render(this.scene, this.camera);
        if (!this.box) return;
        const {clientWidth: width, clientHeight: height} = this.container;
        for (const label of this.labels) {
            const p = label.position.clone().project(this.camera);
            label.element.style.visibility = p.z < 1 ? "visible" : "hidden";
            label.element.style.transform =
                `translate(-50%, -50%) translate(${((p.x + 1) / 2) * width}px, ${((1 - p.y) / 2) * height}px)`;
        }
    }
}

function lines(points, color, opacity) {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.Float32BufferAttribute(points, 3));
    return new THREE.LineSegments(
        geometry,
        new THREE.LineBasicMaterial({color, opacity, transparent: opacity < 1})
    );
}

function clear(group) {
    group.traverse((object) => {
        if (object.geometry) object.geometry.dispose();
        if (object.material) object.material.dispose();
    });
    group.clear();
}
