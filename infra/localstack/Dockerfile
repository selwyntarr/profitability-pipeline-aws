FROM localstack/localstack:4.9
RUN .venv/bin/python -m localstack.cli.lpm install kinesis-mock --target static_libs
RUN file=localstack-core/localstack/services/lambda_/invocation/docker_runtime_executor.py && \
    sed -i 's/CONTAINER_CLIENT.pull_image(image, platform)/image in CONTAINER_CLIENT.get_docker_image_names() or &/' $file && \
    grep -q 'get_docker_image_names() or CONTAINER_CLIENT.pull_image' $file
