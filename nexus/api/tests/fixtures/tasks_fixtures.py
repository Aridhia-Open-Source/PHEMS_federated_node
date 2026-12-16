from pytest import fixture
from copy import deepcopy


@fixture(scope='function')
def task_body(dataset, image_name, project):
    return deepcopy({
        "name": "Test Task",
        "image": image_name,
        "env": {
            "VARIABLE_UNIQUE": 123,
            "USERNAME": "test"
        },
        "dataset": dataset.name,
        "tags": {
            "test_tag": "some content"
        },
        "compute": {}
    })
