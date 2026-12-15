from uuid import UUID
from fastapi import APIRouter, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from fastapi.responses import JSONResponse

from app.models.employee import Employee
from app.schemas.employee import EmployeeCreate, EmployeeUpdate, EmployeeResponse, EmployeeSummaryResponse
from app.core.security import check_password_length, get_password_hash
from app.api.deps import DB, CurrentUser, CurrentAdmin, resolve_company_id

router = APIRouter(prefix="/employees", tags=["employees"])


@router.get("")
async def list_employees(
    db: DB,
    current_user: CurrentUser,
    active_only: bool = True,
    company_id: UUID | None = None,
) -> JSONResponse:
    cid = resolve_company_id(current_user, company_id)
    query = select(Employee).where(Employee.company_id == cid)
    if active_only:
        query = query.where(Employee.is_active == True)
    query = query.order_by(Employee.last_name, Employee.first_name)

    result = await db.execute(query)
    employees = list(result.scalars().all())

    if current_user.is_manager or current_user.is_admin:
        schema = EmployeeResponse
    else:
        schema = EmployeeSummaryResponse

    return JSONResponse(
        content=[schema.model_validate(e, from_attributes=True).model_dump(mode="json") for e in employees]
    )


@router.get("/{employee_id}")
async def get_employee(
    employee_id: UUID,
    db: DB,
    current_user: CurrentUser,
) -> JSONResponse:
    result = await db.execute(
        select(Employee).where(Employee.id == employee_id, Employee.company_id == current_user.company_id)
    )
    employee = result.scalar_one_or_none()

    if not employee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )

    if current_user.is_manager or current_user.is_admin:
        schema = EmployeeResponse
    else:
        schema = EmployeeSummaryResponse

    return JSONResponse(
        content=schema.model_validate(employee, from_attributes=True).model_dump(mode="json")
    )


@router.post("", response_model=EmployeeResponse, status_code=status.HTTP_201_CREATED)
async def create_employee(
    employee_data: EmployeeCreate,
    db: DB,
    current_user: CurrentAdmin,
) -> Employee:
    check_password_length(employee_data.password)
    data = employee_data.model_dump(exclude={"password", "company_id"})
    data["password_hash"] = get_password_hash(employee_data.password)
    # Super-admins can assign to any company; regular admins always use their own
    if employee_data.company_id and employee_data.company_id != current_user.company_id:
        if not current_user.is_super_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Cannot create employee in another company",
            )
        data["company_id"] = employee_data.company_id
    else:
        data["company_id"] = current_user.company_id

    employee = Employee(**data)

    try:
        db.add(employee)
        await db.commit()
        await db.refresh(employee)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Employee with this email already exists",
        )

    return employee


@router.patch("/{employee_id}", response_model=EmployeeResponse)
async def update_employee(
    employee_id: UUID,
    employee_data: EmployeeUpdate,
    db: DB,
    current_user: CurrentAdmin,
) -> Employee:
    result = await db.execute(
        select(Employee).where(Employee.id == employee_id, Employee.company_id == current_user.company_id)
    )
    employee = result.scalar_one_or_none()

    if not employee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )

    update_data = employee_data.model_dump(exclude_unset=True)

    # Handle password separately
    if "password" in update_data:
        new_password = update_data.pop("password")
        if new_password:
            check_password_length(new_password)
            update_data["password_hash"] = get_password_hash(new_password)
            employee.token_version += 1  # sign the employee out everywhere

    for field, value in update_data.items():
        setattr(employee, field, value)

    try:
        await db.commit()
        await db.refresh(employee)
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Employee with this email already exists",
        )

    return employee


@router.delete("/{employee_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_employee(
    employee_id: UUID,
    db: DB,
    current_user: CurrentAdmin,
) -> None:
    result = await db.execute(
        select(Employee).where(Employee.id == employee_id, Employee.company_id == current_user.company_id)
    )
    employee = result.scalar_one_or_none()

    if not employee:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Employee not found",
        )

    # Soft delete - set inactive instead of removing
    employee.is_active = False
    await db.commit()
