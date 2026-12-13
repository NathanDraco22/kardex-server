from fastapi import HTTPException, Response, status
from fastapi.responses import FileResponse
from kardex.core.imports import build_json_inventory_export_document
from kardex.repos.v1.products import ProductsRepository, ProductsDataSource
from kardex.repos.v1.common.filter_params import ProductFilterParams
from services.excel_service import PriceListService, PriceListSheet, PriceListRow

from kardex.tools import BranchNotFound, BranchesTool


class ExportsController:
    def __init__(self, products_repo: ProductsRepository):
        self.products_repo = products_repo
        self.price_list_service = PriceListService()

    async def export_price_list(self, branch_id: str) -> FileResponse:
        rows = []
        async for product in self.products_repo.get_all_product_in_branch_streamed(
            ProductFilterParams(
                branchId=branch_id,
                excludeVariantParents=True,
            )
        ):
            row = PriceListRow(
                code=product.code,
                productName=product.name,
                brandName=product.brandName,
                unitName=product.unitName,
                salePrice=product.saleProfile.salePrice / 100,
                salePrice2=product.saleProfile.salePrice2 / 100,
                salePrice3=product.saleProfile.salePrice3 / 100,
            )
            rows.append(row)

        cuurent_branch = BranchesTool().get_branch_by_id(branch_id)

        if cuurent_branch is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Branch not found",
            )

        sheet = PriceListSheet(
            name="Lista de Precios " + cuurent_branch.name,
            title="Lista de Precios " + cuurent_branch.name,
            subtitle="Generado automáticamente",
            rows=rows,
        )

        file_path = self.price_list_service.create_price_list_xslx([sheet])

        return FileResponse(
            path=file_path,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename="lista_de_precios.xlsx",
        )

    async def export_inventory_json(self, branch_id: str) -> Response:
        try:
            doc = await build_json_inventory_export_document(branch_id)
        except BranchNotFound as ex:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Branch not found",
            ) from ex

        return Response(
            content=doc.model_dump_json(indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": f'attachment; filename="inventory_{branch_id}.json"'
            },
        )


exports_controller = ExportsController(
    products_repo=ProductsRepository(ProductsDataSource())
)
