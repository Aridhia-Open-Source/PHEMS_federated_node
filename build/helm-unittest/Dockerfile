FROM helmunittest/helm-unittest:3.19.0-1.0.3

COPY --chown=helmuser:helmgroup k8s/federated-node/ /apps/chart
COPY --chown=helmuser:helmgroup projects/chart/ /apps/projects-chart
WORKDIR /apps/chart
RUN mkdir artifacts && \
  helm dependencies update

# The node chart (the working directory) and the projects chart
CMD [".", "/apps/projects-chart"]
