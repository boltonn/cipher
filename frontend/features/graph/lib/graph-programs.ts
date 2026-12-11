import { EdgeCurvedArrowProgram } from "@sigma/edge-curve";
import { getIconAtlas } from "@/features/graph/lib/node-glyphs";
import {
  EdgeArrowProgram,
  NodeCircleProgram,
  NodeProgram,
} from "sigma/rendering";
import type { ProgramInfo } from "sigma/rendering";
import type { NodeDisplayData, RenderParams } from "sigma/types";
import { floatColor } from "sigma/utils";

const VERTEX_SHADER = /*glsl*/ `
attribute vec4 a_id;
attribute vec4 a_color;
attribute vec2 a_position;
attribute float a_size;
attribute float a_angle;
attribute float a_icon;

uniform mat3 u_matrix;
uniform float u_sizeRatio;
uniform float u_correctionRatio;

varying vec4 v_color;
varying vec2 v_diffVector;
varying float v_radius;
varying float v_icon;

const float bias = 255.0 / 254.0;
const float marginRatio = 1.05;

void main() {
  float size = a_size * u_correctionRatio / u_sizeRatio * 4.0;
  vec2 diffVector = size * vec2(cos(a_angle), sin(a_angle));
  gl_Position = vec4((u_matrix * vec3(a_position + diffVector * marginRatio, 1)).xy, 0, 1);
  v_diffVector = diffVector;
  v_radius = size / 2.0 / marginRatio;
  v_icon = a_icon;
  #ifdef PICKING_MODE
  v_color = a_id;
  #else
  v_color = a_color;
  #endif
  v_color.a *= bias;
}
`;

const FRAGMENT_SHADER = /*glsl*/ `
precision highp float;

varying vec4 v_color;
varying vec2 v_diffVector;
varying float v_radius;
varying float v_icon;

uniform sampler2D u_atlas;
uniform vec2 u_atlasGrid;
uniform float u_correctionRatio;
uniform float u_cameraAngle;

const vec4 transparent = vec4(0.0);

void main(void) {
  float dist = length(v_diffVector);
  vec4 color = v_color;
  #ifdef PICKING_MODE
  float border = 0.0;
  #else
  float border = 2.0 * u_correctionRatio;
  if (v_icon >= 0.0) {
    float c = cos(-u_cameraAngle);
    float s = sin(-u_cameraAngle);
    vec2 local = mat2(c, s, -s, c) * v_diffVector / v_radius * vec2(0.5, -0.5) + 0.5;
    float index = floor(v_icon + 0.5);
    vec2 cell = vec2(mod(index, u_atlasGrid.x), floor(index / u_atlasGrid.x));
    vec4 texel = texture2D(u_atlas, (cell + clamp(local, 0.0, 1.0)) / u_atlasGrid);
    color = vec4(mix(v_color.rgb, texel.rgb, texel.a), v_color.a);
  }
  #endif
  if (dist < v_radius - border) gl_FragColor = color;
  else if (dist < v_radius) gl_FragColor = mix(transparent, color, (v_radius - dist) / border);
  else gl_FragColor = transparent;
}
`;

const UNIFORMS = [
  "u_matrix",
  "u_sizeRatio",
  "u_correctionRatio",
  "u_cameraAngle",
  "u_atlas",
  "u_atlasGrid",
] as const;

const { FLOAT, UNSIGNED_BYTE, TRIANGLES } = WebGLRenderingContext;

/** One atlas texture per WebGL context, uploaded once and shared by every program on it. */
const atlasTextures = new WeakMap<WebGLRenderingContext, WebGLTexture>();

function atlasTexture(gl: WebGLRenderingContext): WebGLTexture {
  const cached = atlasTextures.get(gl);
  if (cached) return cached;
  const texture = gl.createTexture()!;
  gl.bindTexture(gl.TEXTURE_2D, texture);
  gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, getIconAtlas().canvas);
  gl.generateMipmap(gl.TEXTURE_2D);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR_MIPMAP_LINEAR);
  gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
  atlasTextures.set(gl, texture);
  return texture;
}

/**
 * Disc in the node's `color` with its `icon` (atlas index from `nodeIconIndex`,
 * -1 for none) drawn on top. The atlas is drawn synchronously, so icons show on
 * the very first frame.
 */
class NodeIconProgram extends NodeProgram<(typeof UNIFORMS)[number]> {
  getDefinition() {
    return {
      VERTICES: 3,
      VERTEX_SHADER_SOURCE: VERTEX_SHADER,
      FRAGMENT_SHADER_SOURCE: FRAGMENT_SHADER,
      METHOD: TRIANGLES,
      UNIFORMS,
      ATTRIBUTES: [
        { name: "a_position", size: 2, type: FLOAT },
        { name: "a_size", size: 1, type: FLOAT },
        { name: "a_color", size: 4, type: UNSIGNED_BYTE, normalized: true },
        { name: "a_id", size: 4, type: UNSIGNED_BYTE, normalized: true },
        { name: "a_icon", size: 1, type: FLOAT },
      ],
      CONSTANT_ATTRIBUTES: [{ name: "a_angle", size: 1, type: FLOAT }],
      CONSTANT_DATA: [[0], [(2 * Math.PI) / 3], [(4 * Math.PI) / 3]],
    };
  }

  processVisibleItem(nodeIndex: number, startIndex: number, data: NodeDisplayData) {
    const array = this.array;
    const icon = (data as NodeDisplayData & { icon?: number }).icon;
    array[startIndex++] = data.x;
    array[startIndex++] = data.y;
    array[startIndex++] = data.size;
    array[startIndex++] = floatColor(data.color);
    array[startIndex++] = nodeIndex;
    array[startIndex++] = typeof icon === "number" ? icon : -1;
  }

  setUniforms(params: RenderParams, { gl, uniformLocations }: ProgramInfo) {
    const { columns, rows } = getIconAtlas();
    gl.uniformMatrix3fv(uniformLocations.u_matrix, false, params.matrix);
    gl.uniform1f(uniformLocations.u_sizeRatio, params.sizeRatio);
    gl.uniform1f(uniformLocations.u_correctionRatio, params.correctionRatio);
    gl.uniform1f(uniformLocations.u_cameraAngle, params.cameraAngle);
    gl.uniform2f(uniformLocations.u_atlasGrid, columns, rows);
    gl.uniform1i(uniformLocations.u_atlas, 0);
  }

  protected renderProgram(params: RenderParams, programInfo: ProgramInfo) {
    if (!programInfo.isPicking) {
      const { gl } = programInfo;
      gl.activeTexture(gl.TEXTURE0);
      gl.bindTexture(gl.TEXTURE_2D, atlasTexture(gl));
    }
    super.renderProgram(params, programInfo);
  }
}

/**
 * WebGL programs for the network canvas. Nodes of type `entity` draw their icon
 * from the shared atlas; `circle` is the plain disc used for dimmed nodes. Edges
 * read `curvature` off each edge (set in `buildNetwork`) and render straight or
 * curved by `type`.
 */
export const GRAPH_PROGRAMS = {
  nodeProgramClasses: { entity: NodeIconProgram, circle: NodeCircleProgram },
  edgeProgramClasses: {
    straight: EdgeArrowProgram,
    curved: EdgeCurvedArrowProgram,
  },
};
