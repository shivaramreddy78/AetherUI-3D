import React, { Suspense, useEffect, useMemo } from 'react';
import { Canvas, useLoader, useThree } from '@react-three/fiber';
import { Float } from '@react-three/drei/core/Float.js';
import { OrbitControls } from '@react-three/drei/core/OrbitControls.js';
import { BufferGeometry, Line as ThreeLine, LineBasicMaterial, PerspectiveCamera, TextureLoader, Vector3 } from 'three';
import type { SrsAnalysisResponse } from '../types/srs';

interface SpatialStageProps {
  imageUrl: string | null;
  analysis: SrsAnalysisResponse | null;
  processing: boolean;
}

const Hologram: React.FC<{ imageUrl: string; processing: boolean }> = ({ imageUrl, processing }) => {
  const texture = useLoader(TextureLoader, imageUrl);
  const { width, height } = useThree((state) => state.viewport);
  const fitScale = Math.min(1, (width * 0.82) / 4.28, (height * 0.72) / 2.78);
  return (
    <Float speed={processing ? 2 : 0.8} rotationIntensity={0.04} floatIntensity={0.13}>
      <group scale={fitScale}>
        <mesh>
          <planeGeometry args={[4.2, 2.7]} />
          <meshPhysicalMaterial
            map={texture}
            roughness={0.24}
            metalness={0.2}
            clearcoat={0.8}
            transparent
            opacity={0.92}
            side={2}
          />
        </mesh>
        <mesh position={[0, 0, -0.035]}>
          <boxGeometry args={[4.28, 2.78, 0.08]} />
          <meshBasicMaterial color="#00f0ff" wireframe transparent opacity={0.28} />
        </mesh>
        {processing && (
          <mesh position={[0, 0, 0.07]}>
            <planeGeometry args={[4.25, 0.025]} />
            <meshBasicMaterial color="#00f0ff" transparent opacity={0.8} />
          </mesh>
        )}
      </group>
    </Float>
  );
};

function colorPosition(
  color: SrsAnalysisResponse['dominant_colors'][number],
  index: number,
  count: number,
): [number, number, number] {
  const [red, green, blue] = color.rgb;
  const chroma = (Math.max(red, green, blue) - Math.min(red, green, blue)) / 255;
  const angle = (index / Math.max(1, count)) * Math.PI * 2;
  const radius = 2.8 + chroma * 1.5;
  return [
    Math.cos(angle) * radius,
    (color.luminance - 0.5) * 3.2,
    Math.sin(angle) * radius,
  ];
}

const ContrastBeam: React.FC<{
  from: [number, number, number];
  to: [number, number, number];
  color: string;
}> = ({ from, to, color }) => {
  const line = useMemo(() => {
    const geometry = new BufferGeometry().setFromPoints([
      new Vector3(...from),
      new Vector3(...to),
    ]);
    const material = new LineBasicMaterial({ color, transparent: true, opacity: 0.28 });
    return new ThreeLine(geometry, material);
  }, [color, from, to]);

  useEffect(() => () => {
    line.geometry.dispose();
    line.material.dispose();
  }, [line]);

  return <primitive object={line} />;
};

const ResponsiveCamera: React.FC = () => {
  const camera = useThree((state) => state.camera);
  const { width, height } = useThree((state) => state.size);

  useEffect(() => {
    if (!(camera instanceof PerspectiveCamera) || width <= 0 || height <= 0) return;
    const aspect = width / height;
    const fitDistance = (4.28 * 1.2) / (2 * Math.tan((camera.fov * Math.PI) / 360) * aspect);
    camera.position.setLength(Math.max(9.5, fitDistance));
    camera.lookAt(0, 0, 0);
    camera.updateProjectionMatrix();
  }, [camera, height, width]);

  return null;
};

const SceneContents: React.FC<SpatialStageProps> = ({ imageUrl, analysis, processing }) => {
  const colors = analysis?.dominant_colors ?? [];
  const components = analysis?.detected_components ?? [];
  return (
    <>
      <ResponsiveCamera />
      <ambientLight intensity={0.8} />
      <pointLight position={[3, 4, 5]} color="#00f0ff" intensity={30} />
      <pointLight position={[-4, -2, 2]} color="#8b5cf6" intensity={18} />
      <gridHelper args={[18, 30, '#12364a', '#111c2c']} position={[0, -2.2, 0]} />
      {imageUrl ? (
        <Suspense fallback={null}>
          <Hologram imageUrl={imageUrl} processing={processing} />
        </Suspense>
      ) : (
        <Float speed={0.8} rotationIntensity={0.06} floatIntensity={0.1}>
          <mesh>
            <icosahedronGeometry args={[1.2, 1]} />
            <meshBasicMaterial color="#00f0ff" wireframe transparent opacity={0.42} />
          </mesh>
        </Float>
      )}
      {analysis?.contrast_pairs.map((pair, index) => {
        const fgIndex = colors.findIndex((color) => color.hex === pair.fg);
        const bgIndex = colors.findIndex((color) => color.hex === pair.bg);
        if (fgIndex < 0 || bgIndex < 0) return null;
        return (
          <ContrastBeam
            key={`contrast-${pair.fg}-${pair.bg}-${index}`}
            from={colorPosition(colors[fgIndex], fgIndex, colors.length)}
            to={colorPosition(colors[bgIndex], bgIndex, colors.length)}
            color={pair.wcag_aa ? '#00f0ff' : '#ff2a5f'}
          />
        );
      })}
      {colors.map((color, index) => {
        const point = colorPosition(color, index, colors.length);
        return (
          <group key={`${color.hex}-${index}`}>
            <mesh position={point}>
              <sphereGeometry args={[0.11 + color.coverage_pct / 250, 20, 20]} />
              <meshStandardMaterial
                color={color.hex}
                emissive={color.hex}
                emissiveIntensity={0.5}
                metalness={0.2}
                roughness={0.25}
              />
            </mesh>
          </group>
        );
      })}
      {components.slice(0, 4).map((component, index) => (
        <mesh
          key={`${component.type}-${index}`}
          position={[2.75 + index * 0.22, 1.25 - index * 0.12, -0.5 - component.depth_layer * 0.16]}
        >
          <boxGeometry args={[0.52, 0.3, 0.06]} />
          <meshBasicMaterial color={index % 2 ? '#8b5cf6' : '#00f0ff'} wireframe transparent opacity={0.52} />
        </mesh>
      ))}
      <OrbitControls enablePan enableZoom minDistance={5} maxDistance={15} />
    </>
  );
};

export const SpatialStage: React.FC<SpatialStageProps> = (props) => (
  <div className="srs-stage-canvas" role="img" aria-label="Interactive 3D spatial analysis stage">
    <Canvas camera={{ position: [0, 0, 9.5], fov: 44 }} dpr={[1, 1.5]} gl={{ antialias: true, alpha: true }}>
      <SceneContents {...props} />
    </Canvas>
    <div className="srs-stage-grid" aria-hidden="true" />
    <div className="srs-stage-readout">
      <span>{props.processing ? 'SCANNING INPUT' : props.analysis ? 'SPATIAL ANALYSIS READY' : 'AWAITING INPUT'}</span>
      <span>ORBIT · DRAG TO ROTATE</span>
    </div>
    {props.processing && <div className="srs-scanline" aria-hidden="true" />}
    {props.analysis?.detected_components.map((component, index) => (
      <span
        key={`${component.type}-label-${index}`}
        className="srs-layer-label"
        style={{ top: `${25 + index * 13}%` }}
      >
        L{component.depth_layer} · {component.label}
      </span>
    ))}
  </div>
);
