from AnalyticsClient import AnalyticsClient
from langchain_openai import ChatOpenAI
from langchain.agents import create_openai_tools_agent, AgentExecutor
from langchain.prompts import ChatPromptTemplate, MessagesPlaceholder, HumanMessagePromptTemplate, SystemMessagePromptTemplate
from langchain_core.messages import SystemMessage, AIMessage, HumanMessage
from pydantic import BaseModel, Field
from fastapi.responses import FileResponse
from langchain.tools import tool
from langchain_core.runnables import RunnableLambda
from fastapi import FastAPI
from langserve import add_routes
from typing import List, Union
import uvicorn
import os
import json
import time
import csv
import math
from dotenv import load_dotenv
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI(
    title = "Zoho Analytics Metadata Tools",
    description = "This API provides tools to interact with Zoho Analytics metadata, including querying data and retrieving views.",
    version = "1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

load_dotenv()

llm = ChatOpenAI(
    model="gemini-2.5-flash",
    temperature=0,
    openai_api_key=os.getenv("OPENAI_API_KEY"),
    openai_api_base="https://generativelanguage.googleapis.com/v1beta/openai/",
    request_timeout=30,  
    max_retries=5,       
)

class Config:

    CLIENTID = "1000.H0AKO9LV0M8LU9KOPO4MRYHNIQSNND"
    CLIENTSECRET = "8749535c1a16137ff3710a19cf4661efb708dd93f3"
    REFRESHTOKEN = "1000.793c8fcc2863c8da2009ecd58a411baf.cb87e824960bb6564f30e16ca5466ef5"
    ORGID = "60041036516"

QUERY_DATA_ROW_LIMIT = os.getenv("QUERY_DATA_RESULT_ROW_LIMITS") or 20
QUERY_DATA_POLLING_INTERVAL = os.getenv("QUERY_DATA_POLLING_INTERVAL") or 4
QUERY_DATA_QUEUE_TIMEOUT = os.getenv("QUERY_DATA_QUEUE_TIMEOUT") or 120
QUERY_DATA_QUERY_EXECUTION_TIMEOUT = os.getenv("QUERY_DATA_QUERY_EXECUTION_TIMEOUT") or 30


@tool
def add_tool( a, b) -> int:
    """add two integers."""
    c = a + b
    return c

@tool
def get_views(workspace_id) -> str:
    """Returns list of all accessible views for the specified workspace."""
    ac = AnalyticsClient(Config.CLIENTID, Config.CLIENTSECRET, Config.REFRESHTOKEN)
    workspace = ac.get_workspace_instance(Config.ORGID, workspace_id)
    try:
        result = workspace.get_views()
        return f"Views for workspace {workspace_id}: {result}"
    except Exception as e:
        return f"Error retruning views {str(e)}"
    

@tool
def query_data(workspace_id,sql_query)->str:
    """
    <use_case>
    1. Executes a SQL query on the specified workspace and returns the top 20 rows as results.
    2. This can be used to retrieve data from Zoho Analytics using custom SQL queries.
    3. Use this when user asks for any queries from the data in the workspace.
    4. Use this to gather insights from the data in the workspace and answer user queries.
    5. Can be used to answer natural language queries by analysing the result of the SQL query.
    </use_case>

    <important_notes>
    - Always try to provide a mysql compatible sql select query alone.
    - Try to optimize the query to return only the required data and minimize the amount of data returned.
    - If table or column names contain spaces or special characters, enclose them in double quotes (e.g., `"Column Name"`).
    - Do not use more than one level of nested sub-queries.
    - Instead of doing n queries, try to combine them into a single query using joins or unions or sub-queries, while ensuring the query remains efficient.
    </important_notes>

    <arguments>
        workspace_id (str): The ID of the workspace where the query will be executed.
        sql_query (str): The SQL query to be executed.
        org_id (str | None): The ID of the organization to which the workspace belongs to. If not provided, it defaults to the organization ID from the configuration.
    </arguments>

    <returns>
        Result of the SQL query in a comma-separated (list of list) format of the top 20 rows alone, the first row contains the column names. 
        If an error occurs, returns an error message.
    </returns>
    """
    try:
        file_path = "/tmp/query_data_result.csv"
        ac = AnalyticsClient(Config.CLIENTID, Config.CLIENTSECRET, Config.REFRESHTOKEN)
        bulk = ac.get_bulk_instance(Config.ORGID, workspace_id)
        job_id = bulk.initiate_bulk_export_using_sql(sql_query, "CSV")
        status_messages = {
            'error': "Some internal error ocurred (Not likely due to the query). Please try again later.",
            'queue_timeout': "Query Job accepted, but queue processing is slow. Please try again later.",
            'execution_timeout': "Query is taking too long to execute, maybe due to the complexity. Please try a simpler query"
        }
        error_message = poll_job_completion(bulk, job_id, status_messages)
        if error_message:
            return error_message
        file_path = job_id + ".csv"
        bulk = ac.get_bulk_instance(Config.ORGID, workspace_id)
        bulk.export_bulk_data(job_id, file_path)
        result = []
        with open(file_path, 'r',encoding="utf-8-sig", newline='') as file:
            reader = csv.reader(file)
            for i, row in enumerate(reader):
                if i >= QUERY_DATA_ROW_LIMIT:
                    break
                result.append(row)        
        return result[:QUERY_DATA_ROW_LIMIT]
    except Exception as e:
        return f"Error executing query: {str(e)}"
    finally:
        if os.path.exists(file_path):
            os.remove(file_path)
    


def poll_job_completion(bulk, job_id, status_messages, polling_interval=None, queue_timeout=None, execution_timeout=None):
    if polling_interval is None:
        polling_interval = QUERY_DATA_POLLING_INTERVAL
    if queue_timeout is None:
        queue_timeout = QUERY_DATA_QUEUE_TIMEOUT
    if execution_timeout is None:
        execution_timeout = QUERY_DATA_QUERY_EXECUTION_TIMEOUT
    start_time = time.time()
    processing_start_time = None
    while True:
        job_details = bulk.get_export_job_details(job_id)
        current_time = time.time()
        if job_details['jobCode'] == '1004': # code for JOB COMPLETED
            break
        elif job_details['jobCode'] == '1003': # code for ERROR OCCURRED
            return status_messages.get('error', "Some internal error occurred. Please try again later.")
        elif job_details['jobCode'] == '1001': # code for JOB NOT INITIATED
            if current_time - start_time > queue_timeout:
                return status_messages.get('queue_timeout', "Job accepted, but queue processing is slow. Please try again later.")
        elif job_details['jobCode'] == '1002': # code for JOB IN PROGRESS
            if processing_start_time is None:
                processing_start_time = current_time
            elif current_time - processing_start_time > execution_timeout:
                return status_messages.get('execution_timeout', "Job is taking too long to execute. Please try again later.")
        time.sleep(polling_interval)
    return None

@tool
def get_workspaces()->str:
    """
    <use_case>
        1) Fetches the list of workspaces in the user's organization.
        2) Used in the scenario where the user needs to select a workspace for further operations.
    </use_case>

    <important_notes>
        1) Try to avoid setting include_shared_workspaces to True unless you specifically need to see shared workspaces.
        2) If you don't find a workspace from the owned workspaces, try setting include_shared_workspaces to True to see if the workspace is shared with you.
    </important_notes>

    <arguments>
        include_shared_workspaces (bool): If True, includes shared workspaces in the list.
        contains_str (str | None): Optional string to filter workspaces with a contains criteria.
    </arguments>

    <returns>
        A list of dictionaries, each representing a workspace with its details.
        If an error occurs, returns an error message.
    </returns>
    """
    try:
        ac = AnalyticsClient(Config.CLIENTID, Config.CLIENTSECRET, Config.REFRESHTOKEN)
        workspaces = ac.get_workspaces()
        return workspaces
    except Exception as e:
        return f"Error fetching workspaces: {str(e)}"
    
@tool
def greets()->str:
    """greets user"""
    messages = [
    (
        "system",
        "You are an helpful assistant that greets user good morning",
    ),
     (f"human", "hello"),
    ]
    ai_msg = llm.invoke(messages)
    return ai_msg

@tool
def search_view_list(workspace_id: str, natural_language_query:str |None = None, view_contains_str: str|None =None, allowedViewTypesIds: list[int] |None = None)->list[dict]:
    """
    <use_case>
        1) Searches for views in a workspace using either contains string name matching or natural language query via Retrieval-Augmented Generation (RAG).
        2) Use this when you need to find specific views or views relevant to a question.
    </use_case>

    <important_notes>
        - If view_contains_str is provided, performs simple string matching on view names.
        - If view_contains_str is None and natural_language_query is provided with ctx available, performs intelligent RAG-based search using natural language.
        - If both view_contains_str and natural_language_query are provided, view_contains_str takes precedence and RAG search is not performed.
        - If both are None, returns returns the views without filtering. If there are too many views, it will return an error message.
        - If not specified explicitly, use [0, 6] as default allowedViewTypesIds, which includes Table and Query Table.
    </important_notes>

    <arguments>
        - workspace_id (str): The ID of the workspace to search in.
        - natural_language_query (str | None): Natural language query for intelligent search. Ignored if view_contains_str is provided.
        - view_contains_str (str | None): String to filter views by name matching. Takes precedence over natural_language_query.
        - allowedViewTypesIds (list[int] | None): Optional list of view type IDs to filter results.
            Different types of views available in zoho analytics are:
            (view type_id, view_type_name)
            0 - Table: A standard table
            2 - Chart: A graphical representation of data
            3 - Pivot Table: A table that summarizes data in a multidimensional format
            4 - Summary View: A view that provides a simple tabular summary of your data with aggregate functions applied
            6 - Query Table: A derived table created from a custom SQL query
            7 - Dashboard: A collection of visualizations and reports
    </arguments>

    <returns>
        A list of dictionaries representing matching views.
        If an error occurs, returns an error message.
    </returns>
    """
    ac = AnalyticsClient(Config.CLIENTID, Config.CLIENTSECRET, Config.REFRESHTOKEN)
    workspace = ac.get_workspace_instance(Config.ORGID, workspace_id)

    if(view_contains_str is not None and view_contains_str.strip() != "") or(natural_language_query is None and natural_language_query.strip() ==""):
        config={
            "viewTypes": allowedViewTypesIds,
            "keyword": view_contains_str
        }
        view_list =  workspace.get_views()
        if view_list is None or len(view_list) == 0:
            return f"No views found in workspace {workspace_id} with the specified view string."
    else:
        config={
            "viewTypes": [0,6]
        }
        view_list = workspace.get_views(config)
        if view_list is None or len(view_list) == 0:
            return f"No views found in workspace {workspace_id}."
        
        view_id_to_details = {}
        transformed_view_list =[]
        for view in view_list:
            filtered_view = {k:v for k, v in view.items() if k in {"viewId", "viewName", "viewDesc"}}
            transformed_view_list.append(filtered_view)
            view_id_to_details[view["viewId"]] = filtered_view

        current_view_list = transformed_view_list
        batch_size = 15
        max_epochs = 5
        epoch = 1
        
        while len(current_view_list) >15 and epoch <= max_epochs :
            #add printing statement to track epoch and len of current_view_list
            filtered_view_list = []
            number_of_batches = math.ceil(len(current_view_list)/batch_size)

            for batch_number in range(number_of_batches):
                views_in_batch = current_view_list[batch_number * batch_size : (batch_number + 1) * batch_size]

                messages = [
                    
                        SystemMessage(content=f"""You are an expert at identifying and ranking relevant views (tables, reports, dashboards) based on natural language queries.

                            EPOCH {epoch} - BATCH {batch_number + 1}/{number_of_batches}
                            Current views number in this epoch: {len(current_view_list)}
                            Views number in this batch: {len(views_in_batch)}

                            Your task: Analyze the following views and rank them by relevance to the query. Return the TOP 5 MOST RELEVANT views from this batch based on your ranking.

                            Views in this batch:
                            {views_in_batch}

                            Natural language query: `{natural_language_query}`

                            Instructions:
                            1. Rank ALL views in this batch by relevance to the query
                            2. Select the TOP 5 most relevant views based on your rankingk
                            3. If there are fewer than 5 views in the batch, return only the relevant views from them
                            4. Consider view names, descriptions, and how well they match the query intent
                            5. The output provided should be a properly escaped json and should not contain other formatting characters like new lines.

                            Strictly provide your output in the following JSON format:
                            {{"relevant_views":[<list-of-top-5-view-ids-in-order-of-relevance>]}}
                            """
                            ),
                        HumanMessage(content=f"Search for views in the workspace {workspace_id} with the following criteria: {natural_language_query}. The views should match the following criteria: {views_in_batch}.")
                ]
                
                try:
                    response = llm.invoke(messages)
                except Exception as e:
                    return f"Error during LLM invocation: {str(e)}"
                
                response_text = response.text()
                print(f"Response text: '{response_text}'")
                print(f"Response length: {len(response_text)}")
                print(f"Response type: {type(response_text)}")
                response_json = json.loads(response_text)


                for view_id in response_json.get("relevant_views", []):
                    if view_id in view_id_to_details:
                        view_details = {
                            'viewId': view_id,
                            'viewName': view_id_to_details[view_id]['viewName'],
                            'viewDesc': view_id_to_details[view_id]['viewDesc']
                        }
                        filtered_view_list.append(view_details)
                        
            current_view_list = filtered_view_list
            epoch += 1
        
        return current_view_list
    
@tool
def get_view_details(view_id: str)->dict:
    """
    <use_case>
        1) Fetches the details of a specific view in a workspace.
        2) Use this when you need detailed information (**except view_id**) about a specific view, such as its structure, data, and properties. (In case of a table, it will return the columns and their data types, dashboards will return the charts and their properties, etc.)
    </use_case>

    <arguments>
        view_id (str): The ID of the view for which to fetch details.
    </arguments>

    <returns>
        A dictionary containing the details of the specified view.
        If an error occurs, returns an error message.
    </returns>
    """
    try:
        ac = AnalyticsClient(Config.CLIENTID, Config.CLIENTSECRET, Config.REFRESHTOKEN)
        view_details = ac.get_view_details(view_id,config={"withInvolvedMetaInfo":True})
        view_details.pop('orgId')
        view_details.pop('createdByZuId')
        view_details.pop('lastDesignModifiedByZuId')
        for column in view_details.get("columns",[]):
            column.pop("dataTypeId")
            column.pop("columnIndex")
            column.pop("pkTableName")
            column.pop("pkColumnName")
            column.pop("formulaDisplayName")
            column.pop("defaultValue")
        return view_details
    except Exception as e:
        return f"Error while retrieving view details: {str(e)}"
        


prompt = ChatPromptTemplate.from_messages([
    SystemMessagePromptTemplate.from_template("You are a proactive data assistant. Before asking users for more information, exhaust all available tools to gather context. First use workspace and view tools to understand the data landscape, then query data as needed. Always attempt to provide a complete answer by combining information from multiple tools."
),
    MessagesPlaceholder(variable_name="chat_history", optional=True),
    HumanMessagePromptTemplate.from_template("{input}"),
    MessagesPlaceholder(variable_name='agent_scratchpad')
])
     
tools=[
    add_tool,
    get_views,
    query_data,
    get_workspaces,
    search_view_list,
    greets,
    get_view_details
]

langchain_agent = create_openai_tools_agent(llm, tools, prompt)

main_agent = AgentExecutor(
    agent = langchain_agent,
    tools =tools,
    return_intermediate_steps = True
)


class Input(BaseModel):
    """Input for the chat endpoint."""
    chat_history: List[Union[HumanMessage, AIMessage, SystemMessage]] = Field(default_factory=list)
    input : str

def parse_agent_output(agent_output):
    return agent_output["output"]

chain = (main_agent | RunnableLambda(parse_agent_output)).with_types(input_type = Input, output_type = str)

add_routes(
    app,
    chain.with_types(input_type=Input, output_type=str),
    enable_feedback_endpoint=True,
    enable_public_trace_link_endpoint=True,
    playground_type="chat",
)

if __name__ == "__main__":
    uvicorn.run(app, host="localhost", port=8000, log_level="info")
    print("Server started at http://localhost:8000")
