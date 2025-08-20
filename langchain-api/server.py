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
import time
import csv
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
        with open(file_path, 'r', newline='') as file:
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


prompt = ChatPromptTemplate.from_messages([
    SystemMessagePromptTemplate.from_template("You are a proactive data assistant. Before asking users for more information, exhaust all available tools to gather context.Always attempt to provide a complete answer by combining information from multiple tools."),
    MessagesPlaceholder(variable_name="chat_history", optional=True),
    HumanMessagePromptTemplate.from_template("{input}"),
    MessagesPlaceholder(variable_name='agent_scratchpad')
]

)
     

tools=[
    add_tool,
    get_views,
    query_data,
    get_workspaces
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
