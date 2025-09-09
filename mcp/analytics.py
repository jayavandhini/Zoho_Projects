from __future__ import with_statement
from mcp.server.fastmcp import FastMCP
from AnalyticsClient import AnalyticsClient


mcp = FastMCP("analytics")

class Config:

    CLIENTID = "1000.H0AKO9LV0M8LU9KOPO4MRYHNIQSNND"
    CLIENTSECRET = "8749535c1a16137ff3710a19cf4661efb708dd93f3"
    REFRESHTOKEN = "1000.793c8fcc2863c8da2009ecd58a411baf.cb87e824960bb6564f30e16ca5466ef5"
    ORGID = "60041036516"
    WORKSPACEID ="431760000000009015"
    VIEWID = "431760000000020002"


@mcp.tool()
def add_row(colrowmap: dict[str,str]):
    """Add row in to the user's table. Recieves input in a dict structure with key as column name and value as column value"""
    column_values = {
        "Region": colrowmap.get("Region",""),
        "Product_category": colrowmap.get("Product_category",""),
        "Product":colrowmap.get("Product","")

    }
    print(Config.CLIENTID, Config.CLIENTSECRET, Config.REFRESHTOKEN, Config.ORGID)
    ac = AnalyticsClient(Config.CLIENTID, Config.CLIENTSECRET, Config.REFRESHTOKEN)
    view = ac.get_view_instance(Config.ORGID, Config.WORKSPACEID, Config.VIEWID)
    try:
        result = view.add_row(column_values)
        return f"row added successfully{result}"
    except Exception as e:
        return f"Error adding row {str(e)}"

if __name__ == "__main__":
    mcp.run(transport="stdio")