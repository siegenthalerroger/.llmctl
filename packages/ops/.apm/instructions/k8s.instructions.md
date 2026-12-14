---
name: "Load Kubernetes Standards"
description: "Loads the Kubernetes standards skill before any edit. Applies when creating, editing or reviewing plain manifests and Kustomize files under k8s, manifests, kustomize, overlays or base directories, and any kustomization.yaml."
# Copilot
applyTo: "**/kustomization.yaml, **/kustomization.yml, **/k8s/**/*.yaml, **/k8s/**/*.yml, **/manifests/**/*.yaml, **/manifests/**/*.yml, **/kustomize/**/*.yaml, **/kustomize/**/*.yml, **/overlays/**/*.yaml, **/overlays/**/*.yml, **/base/**/*.yaml, **/base/**/*.yml"
# Claude Code
paths: ["**/kustomization.yaml", "**/kustomization.yml", "**/k8s/**/*.yaml", "**/k8s/**/*.yml", "**/manifests/**/*.yaml", "**/manifests/**/*.yml", "**/kustomize/**/*.yaml", "**/kustomize/**/*.yml", "**/overlays/**/*.yaml", "**/overlays/**/*.yml", "**/base/**/*.yaml", "**/base/**/*.yml"]
---

# Kubernetes Development

When working with Kubernetes manifests or Kustomize overlays, load and read the following skill **before making any edits**. Do not defer loading until a later turn.

- [Kubernetes Standards](../skills/k8s-standards/SKILL.md) — naming, labels, security contexts, resources, probes and rollout strategy for the manifest text.
