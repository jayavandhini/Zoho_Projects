import requests

baseurl = "http://localhost:8000/metadata-tools"
input_data = {"a": 5, "b": 10}

def query():
    response = requests.post(
        f"{baseurl}/invoke",
        json ={
            "input" : {
                "question": "get me the sum of a and b",
                "input": input_data
            }
        }
    )
    return response.json()

def query_views(workspace_id):
    response = requests.post(
        f"{baseurl}/invoke",
        json ={
            "input" : {
                "question": "get me the views for the workspace",
                "input": {"workspace_id": workspace_id}
            }
        }
    )
    return response.json()

def query_data(workspace_id,sql_query):
    response = requests.post(
        f"{baseurl}/invoke",
        json ={
            "input" : {
                "question": "Execute my sql query on the view and return the results",
                "input": {
                    "workspace_id": workspace_id,
                    "sql_query": sql_query,
                    "org_id": "60041036516"
                }
            }
        }
    )
    return response.json()

def query_workspaces():
    response = requests.post(
        f"{baseurl}/invoke",
        json = {
            "question" : "get me the workspaces",
        }
    )
    return response.json()

if __name__ == "__main__":
    result = query()
    print(result)
    view_result = query_views("431760000000009015")
    print(view_result)
    data_result = query_data("431760000000009015", "SELECT * FROM testing_1")
    print(data_result)

